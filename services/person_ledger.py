"""Mesin Saldo Bersih per Orang (Per-Person Ledger & Auto-Netting) berbasis Decimal eksak.

Modul ini 100% deterministik dan bebas ketergantungan SQLite/FastAPI sehingga
dapat dipakai konsisten di backend API, Dashboard, Dompet, Mode Kekayaan,
ekspor Excel, dan pengujian unit.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Any

from models.domain import PersonProfile, ReimbursementEntry
from utils.formatting import (
    format_rupiah,
    format_signed_rupiah,
    to_money_decimal,
    to_money_number,
)


def clean_person_label(raw: str | None) -> str:
    """Membersihkan spasi berlebih di tepi maupun tengah nama orang."""
    return " ".join(str(raw or "").strip().split())


def normalize_person_key(raw: str | None) -> str:
    """Menghasilkan kunci pengelompokan orang yang case-insensitive dan tahan spasi."""
    return clean_person_label(raw).lower()


def format_neat_person_name(raw: str | None) -> str:
    """Merapikan kapitalisasi nama jika seluruh input masih huruf kecil."""
    clean = clean_person_label(raw)
    if not clean:
        return ""
    if clean == clean.lower():
        return " ".join(word[:1].upper() + word[1:] for word in clean.split())
    return clean


def choose_display_name(variants: Sequence[str], profile: PersonProfile | None = None) -> str:
    """Memilih label tampilan terbaik dari profil atau variasi penulisan yang paling rapi."""
    if profile is not None:
        cleaned_profile = clean_person_label(profile.canonical_name)
        if cleaned_profile:
            return cleaned_profile

    cleaned = [clean_person_label(v) for v in variants if clean_person_label(v)]
    if not cleaned:
        return "Teman"

    capitalized = [v for v in cleaned if any(ch.isupper() for ch in v)]
    if capitalized:
        counts = Counter(capitalized)
        last_idx = {v: idx for idx, v in enumerate(capitalized)}
        return max(counts.keys(), key=lambda v: (counts[v], last_idx[v]))

    return format_neat_person_name(cleaned[-1])


def build_profile_lookup(profiles: Sequence[PersonProfile] | None) -> dict[str, PersonProfile]:
    """Membangun indeks normalisasi nama utama dan seluruh alias custom ke profil orang."""
    lookup: dict[str, PersonProfile] = {}
    if not profiles:
        return lookup
    for profile in profiles:
        main_key = normalize_person_key(profile.canonical_name)
        if main_key and main_key not in lookup:
            lookup[main_key] = profile
        for alias in getattr(profile, "aliases", []) or []:
            alias_key = normalize_person_key(alias)
            if alias_key and alias_key not in lookup:
                lookup[alias_key] = profile
    return lookup


def resolve_person_identity(
    raw_name: str | None,
    profiles: Sequence[PersonProfile] | None = None,
) -> tuple[str, str, PersonProfile | None]:
    """Memetakan input nama atau alias menjadi `(person_key, canonical_name, matched_profile)`."""
    cleaned = clean_person_label(raw_name)
    key = cleaned.lower()
    if key == "saya":
        return ("saya", "Saya", None)

    lookup = build_profile_lookup(profiles)
    matched = lookup.get(key)
    if matched is not None:
        canonical = clean_person_label(matched.canonical_name)
        return (canonical.lower(), canonical, matched)
    return (key, cleaned, None)


def reimbursement_remaining_decimal(entry: ReimbursementEntry) -> Decimal:
    """Menghitung sisa tagihan belum lunas satu item dengan presisi 2 desimal."""
    total_d = to_money_decimal(entry.reimbursable_amount)
    paid_d = to_money_decimal(getattr(entry, "paid_amount", 0))
    return max(Decimal("0.00"), total_d - paid_d)


def build_person_ledger(
    reimbursements: Sequence[ReimbursementEntry],
    profiles: Sequence[PersonProfile] | None = None,
) -> dict[str, Any]:
    """Mengelompokkan seluruh Utang, Piutang, dan Split Bill per orang beserta saldo bersih auto-netting."""
    active_rows = [r for r in reimbursements if r.deleted_at is None]
    lookup = build_profile_lookup(profiles)

    grouped: dict[str, dict[str, Any]] = {}
    for entry in active_rows:
        person_key, resolved_name, matched_profile = resolve_person_identity(
            entry.counterparty, profiles
        )
        if not person_key:
            person_key = "teman"
            resolved_name = "Teman"
        if matched_profile is None and person_key in lookup:
            matched_profile = lookup[person_key]

        bucket = grouped.get(person_key)
        if bucket is None:
            bucket = {
                "person_key": person_key,
                "profile": matched_profile,
                "variants": [],
                "entries": [],
            }
            grouped[person_key] = bucket
        elif bucket["profile"] is None and matched_profile is not None:
            bucket["profile"] = matched_profile

        raw_cleaned = clean_person_label(entry.counterparty)
        if raw_cleaned:
            bucket["variants"].append(raw_cleaned)
        elif resolved_name:
            bucket["variants"].append(resolved_name)
        bucket["entries"].append(entry)

    people: list[dict[str, Any]] = []
    total_count = 0
    open_count = 0
    partial_count = 0
    settled_count = 0
    receivable_open_count = 0
    payable_open_count = 0

    receivable_open_total_d = Decimal("0.00")
    payable_open_total_d = Decimal("0.00")
    gross_receivable_d = Decimal("0.00")
    gross_payable_d = Decimal("0.00")
    total_offsettable_d = Decimal("0.00")

    receivable_person_count = 0
    payable_person_count = 0
    even_person_count = 0
    settled_person_count = 0

    for person_key, bucket in grouped.items():
        profile: PersonProfile | None = bucket["profile"]
        entries: list[ReimbursementEntry] = sorted(
            bucket["entries"],
            key=lambda item: (item.transaction_date, item.id or 0),
        )
        display_name = choose_display_name(bucket["variants"], profile=profile)

        raw_variants: list[str] = []
        seen_raw_lower: set[str] = set()
        for v in bucket["variants"]:
            vl = v.lower()
            if vl not in seen_raw_lower:
                seen_raw_lower.add(vl)
                raw_variants.append(v)

        piutang_d = Decimal("0.00")
        utang_d = Decimal("0.00")
        active_items: list[ReimbursementEntry] = []
        settled_items: list[ReimbursementEntry] = []
        rec_active_cnt = 0
        pay_active_cnt = 0
        default_acc_id: int | None = None
        fallback_acc_id: int | None = None
        latest_dt: date = entries[-1].transaction_date

        for r in entries:
            total_count += 1
            if r.account_id is not None:
                fallback_acc_id = int(r.account_id)
            if r.transaction_date > latest_dt:
                latest_dt = r.transaction_date

            rem_d = reimbursement_remaining_decimal(r)
            if r.status in ("open", "partial") and rem_d > Decimal("0.00"):
                open_count += 1
                if r.status == "partial":
                    partial_count += 1
                active_items.append(r)
                if r.account_id is not None:
                    default_acc_id = int(r.account_id)
                if r.direction == "receivable":
                    piutang_d += rem_d
                    receivable_open_count += 1
                    rec_active_cnt += 1
                elif r.direction == "payable":
                    utang_d += rem_d
                    payable_open_count += 1
                    pay_active_cnt += 1
            else:
                settled_count += 1
                settled_items.append(r)

        if default_acc_id is None:
            default_acc_id = fallback_acc_id

        saldo_d = piutang_d - utang_d
        abs_saldo_d = abs(saldo_d)
        offset_d = min(piutang_d, utang_d)
        has_mutual_offset = piutang_d > Decimal("0.00") and utang_d > Decimal("0.00")

        gross_receivable_d += piutang_d
        gross_payable_d += utang_d
        total_offsettable_d += offset_d

        if saldo_d > Decimal("0.00"):
            net_direction = "receivable"
            status_code = "receivable"
            status_label = f"Dia utang {format_rupiah(saldo_d)}"
            receivable_open_total_d += saldo_d
            receivable_person_count += 1
        elif saldo_d < Decimal("0.00"):
            net_direction = "payable"
            status_code = "payable"
            status_label = f"Kamu utang {format_rupiah(abs_saldo_d)}"
            payable_open_total_d += abs_saldo_d
            payable_person_count += 1
        elif len(active_items) > 0:
            net_direction = "even"
            status_code = "even_offset"
            status_label = "Impas (Rp0)"
            even_person_count += 1
        else:
            net_direction = "settled"
            status_code = "settled"
            status_label = "Lunas"
            settled_person_count += 1

        people.append(
            {
                "person_key": person_key,
                "display_name": display_name,
                "profile_id": int(profile.id) if (profile is not None and profile.id is not None) else None,
                "aliases": list(profile.aliases) if profile is not None else [],
                "raw_variants": raw_variants,
                "notes": str(profile.notes or "") if profile is not None else "",
                "total_piutang_aktif": to_money_number(piutang_d),
                "total_piutang_aktif_formatted": format_rupiah(piutang_d),
                "total_utang_aktif": to_money_number(utang_d),
                "total_utang_aktif_formatted": format_rupiah(utang_d),
                "saldo_bersih": to_money_number(saldo_d),
                "saldo_bersih_formatted": format_signed_rupiah(saldo_d),
                "abs_saldo_bersih": to_money_number(abs_saldo_d),
                "abs_saldo_bersih_formatted": format_rupiah(abs_saldo_d),
                "offsettable_amount": to_money_number(offset_d),
                "offsettable_amount_formatted": format_rupiah(offset_d),
                "has_mutual_offset": has_mutual_offset,
                "net_direction": net_direction,
                "status_code": status_code,
                "status_label": status_label,
                "active_item_count": len(active_items),
                "receivable_active_count": rec_active_cnt,
                "payable_active_count": pay_active_cnt,
                "settled_item_count": len(settled_items),
                "total_item_count": len(entries),
                "default_account_id": default_acc_id,
                "latest_activity_date": latest_dt,
                "items": entries,
            }
        )

    people.sort(
        key=lambda p: (
            0 if p["active_item_count"] > 0 else 1,
            0 if p["abs_saldo_bersih"] > 0 else 1,
            -float(p["abs_saldo_bersih"]),
            -p["latest_activity_date"].toordinal(),
            p["display_name"].lower(),
        )
    )

    net_open_total_d = receivable_open_total_d - payable_open_total_d
    active_person_count = receivable_person_count + payable_person_count + even_person_count
    net_active_person_count = receivable_person_count + payable_person_count

    summary = {
        "total_count": total_count,
        "open_count": open_count,
        "partial_count": partial_count,
        "settled_count": settled_count,
        "receivable_open_count": receivable_open_count,
        "payable_open_count": payable_open_count,
        "receivable_open_total": to_money_number(receivable_open_total_d),
        "receivable_open_formatted": format_rupiah(receivable_open_total_d),
        "payable_open_total": to_money_number(payable_open_total_d),
        "payable_open_formatted": format_rupiah(payable_open_total_d),
        "net_open_total": to_money_number(net_open_total_d),
        "net_open_formatted": format_signed_rupiah(net_open_total_d),
        "receivable_person_count": receivable_person_count,
        "payable_person_count": payable_person_count,
        "even_person_count": even_person_count,
        "active_person_count": active_person_count,
        "net_active_person_count": net_active_person_count,
        "settled_person_count": settled_person_count,
        "total_person_count": len(people),
        "gross_receivable_open_total": to_money_number(gross_receivable_d),
        "gross_receivable_open_formatted": format_rupiah(gross_receivable_d),
        "gross_payable_open_total": to_money_number(gross_payable_d),
        "gross_payable_open_formatted": format_rupiah(gross_payable_d),
        "total_offsettable_amount": to_money_number(total_offsettable_d),
        "total_offsettable_formatted": format_rupiah(total_offsettable_d),
    }

    return {
        "people": people,
        "summary": summary,
    }


def rewrite_split_bill_person_names(
    *,
    payer_type: str,
    payer_name: str,
    participants: list[Any],
    shares: list[Any],
    item_assignments: list[list[Any]],
    source_keys: Sequence[str],
    target_name: str,
) -> tuple[bool, str, list[str], list[dict[str, Any]], list[list[Any]]]:
    """Menulis ulang nama partisipan Split Bill dan menggabungkan duplikat secara presisi 2 desimal."""
    target_clean = clean_person_label(target_name)
    target_key = normalize_person_key(target_clean)
    source_set = {normalize_person_key(k) for k in source_keys if normalize_person_key(k)}
    if not target_key or not source_set:
        return (
            False,
            payer_name,
            [str(p) for p in participants],
            [s for s in shares if isinstance(s, dict)],
            item_assignments,
        )

    match_keys = source_set | {target_key}
    changed = False

    new_payer_name = payer_name
    if str(payer_type).strip().lower() == "other" and normalize_person_key(payer_name) in match_keys:
        if clean_person_label(payer_name) != target_clean:
            new_payer_name = target_clean
            changed = True

    new_participants: list[str] = []
    seen_part_keys: set[str] = set()
    for raw_p in participants:
        p_label = clean_person_label(str(raw_p))
        if not p_label:
            continue
        p_key = normalize_person_key(p_label)
        if p_key in match_keys:
            if p_label != target_clean:
                changed = True
            p_label = target_clean
            p_key = target_key
        if p_key in seen_part_keys:
            changed = True
            continue
        seen_part_keys.add(p_key)
        new_participants.append(p_label)

    money_fields = (
        "items_subtotal",
        "tax_share",
        "service_share",
        "fee_share",
        "discount_share",
        "total",
    )
    new_shares: list[dict[str, Any]] = []
    share_index_by_key: dict[str, int] = {}
    for raw_share in shares:
        if not isinstance(raw_share, dict):
            continue
        share = dict(raw_share)
        part_label = clean_person_label(str(share.get("participant", "")))
        part_key = normalize_person_key(part_label)
        if part_key in match_keys:
            if part_label != target_clean:
                changed = True
            share["participant"] = target_clean
            part_key = target_key
        if part_key and part_key in share_index_by_key:
            changed = True
            existing_share = new_shares[share_index_by_key[part_key]]
            for field in money_fields:
                combined = to_money_decimal(existing_share.get(field) or 0) + to_money_decimal(
                    share.get(field) or 0
                )
                existing_share[field] = to_money_number(combined)
            existing_items = list(existing_share.get("items") or [])
            extra_items = list(share.get("items") or [])
            existing_share["items"] = existing_items + extra_items
        else:
            if part_key:
                share_index_by_key[part_key] = len(new_shares)
            new_shares.append(share)

    new_item_assignments: list[list[Any]] = []
    for raw_assign_list in item_assignments:
        merged_entries: list[Any] = []
        target_dict_idx: int | None = None
        target_str_count = 0
        for entry in raw_assign_list:
            if isinstance(entry, str):
                e_label = clean_person_label(entry)
                e_key = normalize_person_key(e_label)
                if e_key in match_keys:
                    if e_label != target_clean:
                        changed = True
                    target_str_count += 1
                    if target_dict_idx is None:
                        target_dict_idx = len(merged_entries)
                        merged_entries.append(target_clean)
                    else:
                        changed = True
                        prev = merged_entries[target_dict_idx]
                        if isinstance(prev, dict):
                            prev_qty = to_money_decimal(prev.get("qty") or prev.get("weight") or 1)
                            prev["qty"] = to_money_number(prev_qty + Decimal("1"))
                        else:
                            merged_entries[target_dict_idx] = {
                                "participant": target_clean,
                                "qty": 2,
                            }
                else:
                    merged_entries.append(entry)
            elif isinstance(entry, dict):
                e_copy = dict(entry)
                name_val = (
                    e_copy.get("participant")
                    or e_copy.get("name")
                    or e_copy.get("person")
                    or ""
                )
                e_label = clean_person_label(str(name_val))
                e_key = normalize_person_key(e_label)
                if e_key in match_keys:
                    if e_label != target_clean:
                        changed = True
                    if "participant" in e_copy or ("name" not in e_copy and "person" not in e_copy):
                        e_copy["participant"] = target_clean
                    if "name" in e_copy:
                        e_copy["name"] = target_clean
                    if "person" in e_copy:
                        e_copy["person"] = target_clean
                    if target_dict_idx is None:
                        target_dict_idx = len(merged_entries)
                        merged_entries.append(e_copy)
                    else:
                        changed = True
                        prev = merged_entries[target_dict_idx]
                        if not isinstance(prev, dict):
                            prev = {"participant": target_clean, "qty": 1}
                            merged_entries[target_dict_idx] = prev
                        for num_field in ("qty", "quantity", "weight", "amount"):
                            if num_field in e_copy and e_copy[num_field] is not None:
                                prev_val = to_money_decimal(prev.get(num_field) or (1 if num_field in ("qty", "quantity", "weight") else 0))
                                add_val = to_money_decimal(e_copy.get(num_field) or 0)
                                prev[num_field] = to_money_number(prev_val + add_val)
                else:
                    merged_entries.append(e_copy)
            else:
                merged_entries.append(entry)
        new_item_assignments.append(merged_entries)

    return changed, new_payer_name, new_participants, new_shares, new_item_assignments

