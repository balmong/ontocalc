"""결정론적 전기요금·3년 TCO·온톨로지 점수·전월세 전환 연산 모듈.

Python 표준 라이브러리만 사용하며, 프론트엔드 JS 계산기와 동일한
rules.json 파라미터 및 half-up 반올림 규칙을 사용한다.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import math
from typing import Any

KST = timezone(timedelta(hours=9))


def round_half_up(value: float) -> int:
    """JS Math.round와 양수 기준 100% 일치하는 반올림(half-up)."""
    if value >= 0:
        return int(math.floor(value + 0.5))
    return -int(math.floor(-value + 0.5))


def round_1(value: float) -> float:
    """소수 첫째 자리 반올림(half-up)."""
    return round_half_up(value * 10.0) / 10.0


def round_2(value: float) -> float:
    """소수 둘째 자리 반올림(half-up)."""
    return round_half_up(value * 100.0) / 100.0


def parse_iso_datetime(iso_str: str) -> datetime:
    """ISO-8601 타임스탬프를 timezone-aware datetime으로 파싱."""
    dt = datetime.fromisoformat(iso_str)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=KST)
    return dt


def price_age_hours(price_checked_at: str, now_dt: datetime | None = None) -> float:
    """가격 확인 시각으로부터 경과 시간(시간 단위)을 반환."""
    ref_now = now_dt if now_dt is not None else datetime.now(KST)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=KST)
    checked_dt = parse_iso_datetime(price_checked_at)
    delta = ref_now - checked_dt
    return delta.total_seconds() / 3600.0


def is_price_fresh(
    price_checked_at: str,
    max_age_hours: float,
    now_dt: datetime | None = None,
) -> bool:
    """가격 확인 시각이 max_age_hours 이내인지 판정."""
    age = price_age_hours(price_checked_at, now_dt=now_dt)
    return 0.0 <= age <= float(max_age_hours)


def estimate_monthly_electricity(
    watt_w: float,
    daily_hours: float,
    days_per_month: int,
    marginal_rate_krw: float,
    rules: dict[str, Any],
) -> dict[str, float | int]:
    """단일 가전 증분 월 전기요금(원) 추정."""
    elec = rules["electricity_residential_low_voltage"]
    climate = float(elec["climate_fee_krw_per_kwh"])
    fuel = float(elec["fuel_adjustment_krw_per_kwh"])
    vat_rate = float(elec["vat_rate"])
    fund_rate = float(elec["fund_rate"])

    monthly_kwh = round_2((float(watt_w) * float(daily_hours) * int(days_per_month)) / 1000.0)
    unit_total = float(marginal_rate_krw) + climate + fuel
    energy_subtotal = monthly_kwh * unit_total
    vat_krw = energy_subtotal * vat_rate
    fund_krw = energy_subtotal * fund_rate
    monthly_bill_krw = round_half_up(energy_subtotal + vat_krw + fund_krw)

    return {
        "monthly_kwh": monthly_kwh,
        "unit_krw_per_kwh": round_2(unit_total),
        "energy_subtotal_krw": round_half_up(energy_subtotal),
        "vat_krw": round_half_up(vat_krw),
        "fund_krw": round_half_up(fund_krw),
        "monthly_bill_krw": monthly_bill_krw,
    }


def estimate_household_progressive_bill(
    total_kwh: float,
    season: str,
    rules: dict[str, Any],
) -> dict[str, float | int | str]:
    """한국 주택용 전력(저압) 전체 가구 누진제 추정 요금."""
    elec = rules["electricity_residential_low_voltage"]
    season_key = season if season in elec["seasons"] else elec["default_season"]
    tiers = elec["seasons"][season_key]["tiers"]

    remaining = max(0.0, float(total_kwh))
    prev_limit = 0.0
    energy_charge = 0.0
    base_krw = tiers[0]["base_krw"]
    applied_tier = 1

    for idx, tier in enumerate(tiers, start=1):
        max_kwh = tier["max_kwh"]
        rate = float(tier["energy_krw_per_kwh"])
        if max_kwh is None:
            if remaining > 0:
                energy_charge += remaining * rate
                base_krw = tier["base_krw"]
                applied_tier = idx
                remaining = 0.0
        else:
            band = float(max_kwh) - prev_limit
            used_in_band = min(remaining, band)
            if used_in_band > 0:
                energy_charge += used_in_band * rate
                base_krw = tier["base_krw"]
                applied_tier = idx
                remaining -= used_in_band
            prev_limit = float(max_kwh)

    climate = max(0.0, float(total_kwh)) * float(elec["climate_fee_krw_per_kwh"])
    fuel = max(0.0, float(total_kwh)) * float(elec["fuel_adjustment_krw_per_kwh"])
    subtotal = float(base_krw) + energy_charge + climate + fuel
    vat = subtotal * float(elec["vat_rate"])
    fund = subtotal * float(elec["fund_rate"])
    total_bill = round_half_up(subtotal + vat + fund)

    return {
        "season": season_key,
        "total_kwh": round_2(max(0.0, float(total_kwh))),
        "applied_tier": applied_tier,
        "base_krw": int(base_krw),
        "energy_charge_krw": round_half_up(energy_charge),
        "climate_and_fuel_krw": round_half_up(climate + fuel),
        "total_bill_krw": total_bill,
    }


def calculate_product_metrics(
    product: dict[str, Any],
    rules: dict[str, Any],
    price_valid: bool = True,
    daily_hours: float | None = None,
    days_per_month: int | None = None,
    marginal_rate_krw: float | None = None,
    active_months_override: int | None = None,
) -> dict[str, Any]:
    """단일 가전 엔터티의 전기요금·연간 유지비·3년 TCO·온톨로지 점수 계산."""
    elec = rules["electricity_residential_low_voltage"]
    tco_cfg = rules["tco_and_score"]
    cat_cfg = tco_cfg["categories"][product["category"]]
    weights = tco_cfg["score_weights"]

    hours = float(product["daily_hours_default"]) if daily_hours is None else float(daily_hours)
    days = int(elec["default_days_per_month"]) if days_per_month is None else int(days_per_month)
    rate = float(elec["default_marginal_krw_per_kwh"]) if marginal_rate_krw is None else float(marginal_rate_krw)
    active_months = (
        int(cat_cfg["active_months_per_year"])
        if active_months_override is None
        else int(active_months_override)
    )
    horizon_years = int(tco_cfg["horizon_years"])

    elec_res = estimate_monthly_electricity(
        watt_w=float(product["watt_w"]),
        daily_hours=hours,
        days_per_month=days,
        marginal_rate_krw=rate,
        rules=rules,
    )
    monthly_elec_krw = int(elec_res["monthly_bill_krw"])
    annual_elec_krw = monthly_elec_krw * active_months
    annual_filter_krw = int(product["annual_filter_krw"])
    annual_running_krw = annual_elec_krw + annual_filter_krw
    monthly_equiv_running_krw = round_half_up(annual_running_krw / 12.0)
    running_3yr_krw = annual_running_krw * horizon_years

    price_krw = int(product["price_krw"]) if price_valid and product.get("price_krw") is not None else None
    tco_3yr_krw = (price_krw + running_3yr_krw) if price_krw is not None else None

    # 온톨로지 가성비/적합도 점수 (100점 만점, 결정론적 공식)
    w_power = float(weights["power_efficiency"])
    w_cost = float(weights["running_cost"])
    w_noise = float(weights["low_noise"])
    w_maint = float(weights["maintenance_ease"])

    ref_watt = float(cat_cfg["ref_watt_w"])
    ref_run = float(cat_cfg["ref_annual_running_krw"])
    noise_min = float(cat_cfg["ref_noise_min_db"])
    noise_span = float(cat_cfg["ref_noise_span_db"])

    score_power = max(0.0, min(w_power, w_power * (1.0 - float(product["watt_w"]) / ref_watt)))
    score_cost = max(0.0, min(w_cost, w_cost * (1.0 - annual_running_krw / ref_run)))
    noise_excess = max(0.0, float(product["noise_db"]) - noise_min)
    score_noise = max(0.0, min(w_noise, w_noise * (1.0 - noise_excess / noise_span)))
    if annual_filter_krw == 0:
        score_maint = w_maint
    else:
        score_maint = max(1.0, min(w_maint, w_maint * (1.0 - annual_filter_krw / 100000.0)))

    total_score = round_1(score_power + score_cost + score_noise + score_maint)

    return {
        "product_id": product["id"],
        "daily_hours": hours,
        "days_per_month": days,
        "marginal_rate_krw": rate,
        "active_months_per_year": active_months,
        "monthly_kwh": elec_res["monthly_kwh"],
        "monthly_electricity_krw": monthly_elec_krw,
        "annual_electricity_krw": annual_elec_krw,
        "annual_filter_krw": annual_filter_krw,
        "annual_running_krw": annual_running_krw,
        "monthly_equiv_running_krw": monthly_equiv_running_krw,
        "running_3yr_krw": running_3yr_krw,
        "price_valid": bool(price_valid),
        "price_krw": price_krw,
        "tco_3yr_krw": tco_3yr_krw,
        "ontology_score": total_score,
        "score_breakdown": {
            "power_efficiency": round_1(score_power),
            "running_cost": round_1(score_cost),
            "low_noise": round_1(score_noise),
            "maintenance_ease": round_1(score_maint),
        },
    }


def compare_products(
    prod_a: dict[str, Any],
    prod_b: dict[str, Any],
    rules: dict[str, Any],
    price_valid_a: bool = True,
    price_valid_b: bool = True,
    daily_hours: float | None = None,
    days_per_month: int | None = None,
    marginal_rate_krw: float | None = None,
) -> dict[str, Any]:
    """동일 카테고리 2개 모델 1:1 비교 델타 및 손익분기 개월 수 계산."""
    # 1:1 공정 비교 시 사용자 지정 시간이 없으면 두 모델 기본 시간의 평균이 아닌 각 모델 기본값 또는 공통값 사용
    # 공통 비교 기준을 명확히 하기 위해 기본값은 prod_a와 prod_b의 기본 사용시간 중 첫 번째(또는 동일 카테고리 표준값) 적용
    common_hours = daily_hours if daily_hours is not None else float(prod_a["daily_hours_default"])
    metrics_a = calculate_product_metrics(
        prod_a,
        rules,
        price_valid=price_valid_a,
        daily_hours=common_hours,
        days_per_month=days_per_month,
        marginal_rate_krw=marginal_rate_krw,
    )
    metrics_b = calculate_product_metrics(
        prod_b,
        rules,
        price_valid=price_valid_b,
        daily_hours=common_hours,
        days_per_month=days_per_month,
        marginal_rate_krw=marginal_rate_krw,
    )

    # 월 전기요금 차이 및 연간 유지비 차이
    monthly_elec_diff_krw = abs(metrics_a["monthly_electricity_krw"] - metrics_b["monthly_electricity_krw"])
    annual_running_diff_krw = abs(metrics_a["annual_running_krw"] - metrics_b["annual_running_krw"])
    monthly_running_saving_krw = round_half_up(annual_running_diff_krw / 12.0)
    running_3yr_diff_krw = abs(metrics_a["running_3yr_krw"] - metrics_b["running_3yr_krw"])

    if metrics_a["annual_running_krw"] < metrics_b["annual_running_krw"]:
        cheaper_running_id = prod_a["id"]
    elif metrics_b["annual_running_krw"] < metrics_a["annual_running_krw"]:
        cheaper_running_id = prod_b["id"]
    else:
        cheaper_running_id = None

    both_prices_valid = (metrics_a["tco_3yr_krw"] is not None) and (metrics_b["tco_3yr_krw"] is not None)
    tco_3yr_diff_krw: int | None = None
    cheaper_tco_id: str | None = None
    break_even_months: float | None = None
    break_even_summary: str

    if both_prices_valid:
        tco_a = int(metrics_a["tco_3yr_krw"])
        tco_b = int(metrics_b["tco_3yr_krw"])
        tco_3yr_diff_krw = abs(tco_a - tco_b)
        if tco_a < tco_b:
            cheaper_tco_id = prod_a["id"]
        elif tco_b < tco_a:
            cheaper_tco_id = prod_b["id"]

        price_a = int(metrics_a["price_krw"])
        price_b = int(metrics_b["price_krw"])
        run_a = int(metrics_a["annual_running_krw"])
        run_b = int(metrics_b["annual_running_krw"])
        active_months = int(metrics_a["active_months_per_year"])
        # 실제 가동 월 기준 월간 유지비 (연간유지비 / 연간가동개월)
        active_monthly_a = run_a / float(active_months)
        active_monthly_b = run_b / float(active_months)

        if price_a == price_b:
            break_even_months = 0.0
            break_even_summary = "두 모델의 초기 기기 가격이 같아 첫 달부터 유지비가 적은 모델이 유리합니다."
        else:
            # 비싼 모델과 저렴한 모델 판별
            if price_a > price_b:
                expensive_name = prod_a["name"]
                cheap_name = prod_b["name"]
                price_gap = price_a - price_b
                monthly_gain = active_monthly_b - active_monthly_a
            else:
                expensive_name = prod_b["name"]
                cheap_name = prod_a["name"]
                price_gap = price_b - price_a
                monthly_gain = active_monthly_a - active_monthly_b

            if monthly_gain > 0:
                break_even_months = round_1(price_gap / monthly_gain)
                break_even_summary = (
                    f"{expensive_name}이(가) 초기 가격 {price_gap:,}원 더 높지만, "
                    f"가동월당 유지비 절감으로 약 {break_even_months}가동개월 사용 시 초기 가격 차이를 회수합니다."
                )
            else:
                break_even_months = None
                break_even_summary = (
                    f"{cheap_name}이(가) 초기 가격과 연간 유지비 모두 같거나 낮아 "
                    f"별도 손익분기 기간 없이 비용 측면에서 유리합니다."
                )
    else:
        break_even_summary = (
            "기준 가격 확인 시각이 24시간을 초과해 초기 가격 기반 손익분기 계산을 일시 숨김 처리했습니다. "
            "아래 3년 유지비(전기+필터) 비교를 참고하세요."
        )

    return {
        "common_daily_hours": common_hours,
        "metrics_a": metrics_a,
        "metrics_b": metrics_b,
        "monthly_electricity_diff_krw": monthly_elec_diff_krw,
        "monthly_running_saving_krw": monthly_running_saving_krw,
        "annual_running_diff_krw": annual_running_diff_krw,
        "running_3yr_diff_krw": running_3yr_diff_krw,
        "tco_3yr_diff_krw": tco_3yr_diff_krw,
        "cheaper_running_id": cheaper_running_id,
        "cheaper_tco_id": cheaper_tco_id,
        "break_even_months": break_even_months,
        "break_even_summary": break_even_summary,
    }


def calculate_jeonse_to_wolse(
    jeonse_deposit_krw: int,
    target_deposit_krw: int,
    base_rate_percent: float,
    rules: dict[str, Any],
    custom_rate_percent: float | None = None,
) -> dict[str, Any]:
    """전세 → 반전세/월세 전환 계산 (주택임대차보호법 법정 전환율 상한 반영)."""
    jw = rules["jeonse_wolse"]
    addon = float(jw["legal_addon_percent"])
    cap = float(jw["legal_cap_percent"])

    legal_max_rate = round_2(min(cap, float(base_rate_percent) + addon))
    applied_rate = legal_max_rate if custom_rate_percent is None else round_2(float(custom_rate_percent))
    exceeds_legal_cap = applied_rate > legal_max_rate

    converted_principal = max(0, int(jeonse_deposit_krw) - int(target_deposit_krw))
    monthly_rent_krw = round_half_up(converted_principal * (applied_rate / 100.0) / 12.0)
    legal_max_monthly_rent_krw = round_half_up(converted_principal * (legal_max_rate / 100.0) / 12.0)
    annual_rent_krw = monthly_rent_krw * 12
    two_year_rent_krw = monthly_rent_krw * 24

    return {
        "jeonse_deposit_krw": int(jeonse_deposit_krw),
        "target_deposit_krw": int(target_deposit_krw),
        "converted_principal_krw": converted_principal,
        "base_rate_percent": round_2(float(base_rate_percent)),
        "legal_max_rate_percent": legal_max_rate,
        "applied_rate_percent": applied_rate,
        "exceeds_legal_cap": exceeds_legal_cap,
        "monthly_rent_krw": monthly_rent_krw,
        "legal_max_monthly_rent_krw": legal_max_monthly_rent_krw,
        "monthly_over_legal_krw": max(0, monthly_rent_krw - legal_max_monthly_rent_krw),
        "annual_rent_krw": annual_rent_krw,
        "two_year_rent_krw": two_year_rent_krw,
    }


def calculate_wolse_to_jeonse(
    deposit_krw: int,
    monthly_rent_krw: int,
    applied_rate_percent: float,
) -> dict[str, Any]:
    """월세 → 전세 환산 보증금 역산."""
    rate = float(applied_rate_percent)
    if rate <= 0:
        raise ValueError("전환율은 0보다 커야 합니다.")
    converted_deposit = round_half_up((int(monthly_rent_krw) * 12.0) / (rate / 100.0))
    equivalent_jeonse = int(deposit_krw) + converted_deposit
    return {
        "deposit_krw": int(deposit_krw),
        "monthly_rent_krw": int(monthly_rent_krw),
        "applied_rate_percent": round_2(rate),
        "converted_deposit_krw": converted_deposit,
        "equivalent_jeonse_krw": equivalent_jeonse,
    }
