"""OntoCalc & Check 골든 계산 및 적대적 컴플라이언스 게이트 테스트."""

from __future__ import annotations

from datetime import datetime, timedelta
import json
from pathlib import Path
import shutil
import tempfile
import unittest

import sys

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from engine.builder import build_site
from engine.calculator import (
    KST,
    calculate_jeonse_to_wolse,
    calculate_product_metrics,
    calculate_wolse_to_jeonse,
    compare_products,
    estimate_household_progressive_bill,
    estimate_monthly_electricity,
    parse_iso_datetime,
)
from gate.check import PageInspector, run_compliance_gate


class TestOntoCalc(unittest.TestCase):
    """골든 계산 + 빌드 + CI 컴플라이언스 게이트 차단 검증."""

    def setUp(self) -> None:
        self.data_dir = ROOT_DIR / "data"
        self.rules = json.loads((self.data_dir / "rules.json").read_text(encoding="utf-8"))
        self.products = json.loads((self.data_dir / "products.json").read_text(encoding="utf-8"))
        checked_dt = parse_iso_datetime(self.products[0]["price_checked_at"]).astimezone(KST)
        self.ref_fresh_now = checked_dt + timedelta(hours=1)
        self.ref_stale_now = checked_dt + timedelta(hours=30)  # 24시간 초과 경과

    def _copy_data(self, tmp_root: Path) -> tuple[Path, Path]:
        d_data = tmp_root / "data"
        d_dist = tmp_root / "dist"
        shutil.copytree(self.data_dir, d_data)
        return d_data, d_dist

    def test_golden_electricity_and_tco(self) -> None:
        """골든 케이스: 월 전기요금·연간 유지비·3년 TCO·손익분기 개월 수 검증."""
        # 1) 380W * 8h * 30d = 91.2 kWh -> 91.2 * (214.6 + 9 + 5) * 1.137 = 23704.53984 -> 23705원
        res_steam = estimate_monthly_electricity(380, 8, 30, 214.6, self.rules)
        self.assertEqual(res_steam["monthly_kwh"], 91.2)
        self.assertEqual(res_steam["monthly_bill_krw"], 23705)

        # 2) 14W * 10h * 30d = 4.2 kWh -> 4.2 * 228.6 * 1.137 = 1091.65644 -> 1092원
        res_evap = estimate_monthly_electricity(14, 10, 30, 214.6, self.rules)
        self.assertEqual(res_evap["monthly_kwh"], 4.2)
        self.assertEqual(res_evap["monthly_bill_krw"], 1092)

        # 3) 누진제 전체 가구 추정 (350 kWh, 기타 계절 2단계)
        hh = estimate_household_progressive_bill(350, "other", self.rules)
        self.assertEqual(hh["applied_tier"], 2)
        self.assertEqual(hh["base_krw"], 1600)
        self.assertGreater(hh["total_bill_krw"], 60000)

        # 4) 1:1 비교 (가열식 vs 기화식) 3년 TCO & 손익분기
        prod_steam = next(p for p in self.products if p["id"] == "hum-steam-400")
        prod_evap = next(p for p in self.products if p["id"] == "hum-evap-450")
        m_steam = calculate_product_metrics(prod_steam, self.rules, price_valid=True, daily_hours=8)
        self.assertEqual(m_steam["annual_electricity_krw"], 23705 * 5)
        self.assertEqual(m_steam["tco_3yr_krw"], int(prod_steam["price_krw"]) + (23705 * 5) * 3)

        # 손익분기 검증용(초기 가격이 더 높은 저전력 모델 시나리오)
        prod_evap_high_init = dict(prod_evap, price_krw=int(prod_steam["price_krw"]) + 70000)
        comp = compare_products(prod_steam, prod_evap_high_init, self.rules, price_valid_a=True, price_valid_b=True, daily_hours=8)
        self.assertEqual(comp["cheaper_running_id"], "hum-evap-450")
        self.assertIsNotNone(comp["break_even_months"])
        self.assertGreater(comp["break_even_months"], 0.0)

    def test_golden_jeonse_wolse(self) -> None:
        """골든 케이스: 전월세 법정 전환율 상한·월세·역산 전세금 검증."""
        # 전세 3억 -> 보증금 1억 (차액 2억), 기준금리 3.0% -> 상한 5.0% -> 월 833,333원
        res = calculate_jeonse_to_wolse(300_000_000, 100_000_000, 3.0, self.rules)
        self.assertEqual(res["legal_max_rate_percent"], 5.0)
        self.assertEqual(res["monthly_rent_krw"], 833333)
        self.assertFalse(res["exceeds_legal_cap"])

        # 임대인 제시 6.5% -> 상한 초과 경고
        over = calculate_jeonse_to_wolse(300_000_000, 100_000_000, 3.0, self.rules, custom_rate_percent=6.5)
        self.assertTrue(over["exceeds_legal_cap"])
        self.assertGreater(over["monthly_over_legal_krw"], 0)

        # 연 10% 상한 캡 검증 (기준금리 9.0% + 2.0%p = 11.0% -> 10.0% 캡)
        capped = calculate_jeonse_to_wolse(200_000_000, 100_000_000, 9.0, self.rules)
        self.assertEqual(capped["legal_max_rate_percent"], 10.0)

        # 월세 80만원, 보증금 5천만원, 전환율 5.0% -> 환산 보증금 1.92억 + 0.5억 = 2.42억
        rev = calculate_wolse_to_jeonse(50_000_000, 800_000, 5.0)
        self.assertEqual(rev["converted_deposit_krw"], 192_000_000)
        self.assertEqual(rev["equivalent_jeonse_krw"], 242_000_000)

    def test_full_build_and_gate_pass(self) -> None:
        """기본 데이터 전체 빌드 및 G1~G4 게이트 정상 PASS 검증."""
        with tempfile.TemporaryDirectory() as tmp:
            d_data, d_dist = self._copy_data(Path(tmp))
            manifest = build_site(d_data, d_dist, now_dt=self.ref_fresh_now)
            self.assertGreaterEqual(manifest["compare_page_count"], 8)
            passed, errors, summary = run_compliance_gate(d_data, d_dist, now_dt=self.ref_fresh_now)
            self.assertTrue(passed, msg=f"예상치 못한 게이트 실패: {errors}")
            has_aff = any(p.get("affiliate_url") for p in self.products)
            if has_aff:
                self.assertGreater(summary["sponsored_links"], 0)
            else:
                self.assertEqual(summary["sponsored_links"], 0)

    def test_forbidden_term_blocks_gate(self) -> None:
        """G3: 금지어('최저가', '호흡기 개선') 주입 시 gate/check.py FAIL 차단 검증."""
        with tempfile.TemporaryDirectory() as tmp:
            d_data, d_dist = self._copy_data(Path(tmp))
            prods_path = d_data / "products.json"
            prods = json.loads(prods_path.read_text(encoding="utf-8"))
            prods[0]["pros"].append("겨울철 최저가 수준이며 호흡기 개선에 좋습니다.")
            prods_path.write_text(json.dumps(prods, ensure_ascii=False, indent=2), encoding="utf-8")

            build_site(d_data, d_dist, now_dt=self.ref_fresh_now)
            passed, errors, _ = run_compliance_gate(d_data, d_dist, now_dt=self.ref_fresh_now)
            self.assertFalse(passed)
            self.assertTrue(any("[G3]" in e and "최저가" in e for e in errors), msg=errors)
            self.assertTrue(any("[G3]" in e and "호흡기 개선" in e for e in errors), msg=errors)

    def test_active_affiliate_with_ftc_passes_and_missing_ftc_blocks(self) -> None:
        """G1: 허용 도메인 제휴 링크 + 최상단 공정위 문구 PASS, 공정위 문구 제거 시 FAIL 차단."""
        with tempfile.TemporaryDirectory() as tmp:
            d_data, d_dist = self._copy_data(Path(tmp))
            prods_path = d_data / "products.json"
            prods = json.loads(prods_path.read_text(encoding="utf-8"))
            prods[0]["affiliate_url"] = "https://link.coupang.com/a/exampleDemo01"
            prods_path.write_text(json.dumps(prods, ensure_ascii=False, indent=2), encoding="utf-8")

            build_site(d_data, d_dist, now_dt=self.ref_fresh_now)
            passed, errors, summary = run_compliance_gate(d_data, d_dist, now_dt=self.ref_fresh_now)
            self.assertTrue(passed, msg=f"정상 제휴 빌드 실패: {errors}")
            self.assertGreater(summary["sponsored_links"], 0)

            # 공정위 문구 강제 삭제 -> G1 하드 차단 검증
            target_html = d_dist / "compare" / "hum-steam-400-vs-hum-evap-450.html"
            raw = target_html.read_text(encoding="utf-8")
            broken = raw.replace(
                '<div class="ftc-notice" role="note">이 포스팅은 쿠팡 파트너스 활동의 일환으로, 이에 따른 일정액의 수수료를 제공받습니다.</div>',
                "",
            )
            target_html.write_text(broken, encoding="utf-8")

            passed2, errors2, _ = run_compliance_gate(d_data, d_dist, now_dt=self.ref_fresh_now)
            self.assertFalse(passed2)
            self.assertTrue(any("[G1]" in e and "ftc-notice" in e for e in errors2), msg=errors2)

    def test_disallowed_shortener_domain_blocks_gate(self) -> None:
        """G1: 허용 도메인 외 단축 URL(bit.ly)이 HTML에 삽입되면 FAIL 차단."""
        with tempfile.TemporaryDirectory() as tmp:
            d_data, d_dist = self._copy_data(Path(tmp))
            build_site(d_data, d_dist, now_dt=self.ref_fresh_now)

            target_html = d_dist / "compare" / "hum-steam-400-vs-hum-evap-450.html"
            raw = target_html.read_text(encoding="utf-8")
            injected = raw.replace(
                "</body>",
                '<a href="https://bit.ly/unauthorized" rel="sponsored" data-affiliate="true">이동</a></body>',
            )
            target_html.write_text(injected, encoding="utf-8")

            passed, errors, _ = run_compliance_gate(d_data, d_dist, now_dt=self.ref_fresh_now)
            self.assertFalse(passed)
            self.assertTrue(any("bit.ly" in e for e in errors), msg=errors)

    def test_kill_switch_monetization_disabled(self) -> None:
        """G4: monetization_enabled=false 시 제휴 URL이 있어도 dist 내 제휴 링크 0건 보장."""
        with tempfile.TemporaryDirectory() as tmp:
            d_data, d_dist = self._copy_data(Path(tmp))
            cfg_path = d_data / "config.json"
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            cfg["monetization_enabled"] = False
            cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")

            prods_path = d_data / "products.json"
            prods = json.loads(prods_path.read_text(encoding="utf-8"))
            prods[0]["affiliate_url"] = "https://link.coupang.com/a/exampleDemo01"
            prods[1]["affiliate_url"] = "https://coupa.ng/exampleDemo02"
            prods_path.write_text(json.dumps(prods, ensure_ascii=False, indent=2), encoding="utf-8")

            build_site(d_data, d_dist, now_dt=self.ref_fresh_now)
            passed, errors, summary = run_compliance_gate(d_data, d_dist, now_dt=self.ref_fresh_now)
            self.assertTrue(passed, msg=f"긴급 중지 스위치 빌드 실패: {errors}")
            self.assertEqual(summary["sponsored_links"], 0)
            for p in d_dist.rglob("*.html"):
                text = p.read_text(encoding="utf-8")
                inspector = PageInspector()
                inspector.feed(text)
                for link in inspector.links:
                    self.assertNotIn("sponsored", link["rel"].lower())
                    self.assertNotEqual(link["data_affiliate"].lower(), "true")
                self.assertNotIn("link.coupang.com", text)
                self.assertNotIn("coupa.ng", text)
                self.assertNotIn('class="ftc-notice"', text)
                self.assertNotIn('class="sticky-cta-bar"', text)

    def test_date_guard_and_no_external_cdn(self) -> None:
        """전역 날짜 입력 규칙(min/max, 범위 밖 미초기화) 및 외부 CDN 0건 검증."""
        with tempfile.TemporaryDirectory() as tmp:
            d_data, d_dist = self._copy_data(Path(tmp))
            build_site(d_data, d_dist, now_dt=self.ref_fresh_now)

            jw_html = (d_dist / "calc" / "jeonse-wolse.html").read_text(encoding="utf-8")
            inspector = PageInspector()
            inspector.feed(jw_html)
            self.assertEqual(len(inspector.date_inputs), 1)
            self.assertEqual(inspector.date_inputs[0]["min"], "1900-01-01")
            self.assertEqual(inspector.date_inputs[0]["max"], "2099-12-31")
            self.assertEqual(inspector.external_assets, [])

            js_text = (d_dist / "assets" / "calc.js").read_text(encoding="utf-8")
            self.assertIn('inputEl.setAttribute("min", "1900-01-01")', js_text)
            self.assertIn('inputEl.setAttribute("max", "2099-12-31")', js_text)
            # 범위 밖 분기에서는 inputEl.value를 비우지 않고 안내 메시지만 표시해야 함
            range_block = js_text.split('val < "1900-01-01" || val > "2099-12-31"')[1].split("return;")[0]
            self.assertNotIn("inputEl.value =", range_block)

    def test_stale_price_hidden_after_24h_and_gate_enforces(self) -> None:
        """G2: 24시간 초과 시 가격 자동 숨김 + 강제 노출 시 게이트 FAIL 차단 검증."""
        with tempfile.TemporaryDirectory() as tmp:
            d_data, d_dist = self._copy_data(Path(tmp))
            build_site(d_data, d_dist, now_dt=self.ref_stale_now)

            # 1) 자동 숨김 정상 동작 및 G2 PASS 확인
            passed, errors, _ = run_compliance_gate(d_data, d_dist, now_dt=self.ref_stale_now)
            self.assertTrue(passed, msg=f"만료 가격 자동 숨김 후 게이트 실패: {errors}")

            target_html = d_dist / "compare" / "hum-steam-400-vs-hum-evap-450.html"
            html_text = target_html.read_text(encoding="utf-8")
            self.assertIn('data-price-rendered="false"', html_text)
            self.assertIn("24시간을 초과해 가격 표시를 일시 중단했습니다", html_text)
            self.assertNotIn('data-product-price="hum-steam-400" data-price-rendered="true"', html_text)

            # 2) 만료된 가격을 강제로 렌더링하면 G2가 FAIL 차단하는지 확인
            tampered = html_text.replace(
                'data-product-price="hum-steam-400" data-price-rendered="false"',
                'data-product-price="hum-steam-400" data-price-rendered="true"',
            )
            target_html.write_text(tampered, encoding="utf-8")
            passed2, errors2, _ = run_compliance_gate(d_data, d_dist, now_dt=self.ref_stale_now)
            self.assertFalse(passed2)
            self.assertTrue(any("[G2]" in e for e in errors2), msg=errors2)

    def test_image_domain_whitelist_and_site_verification_meta(self) -> None:
        """G4: coupangcdn.com 이미지만 허용, 비허용 외부 이미지 차단 + 구글/네이버 인증 메타 검증."""
        with tempfile.TemporaryDirectory() as tmp:
            d_data, d_dist = self._copy_data(Path(tmp))
            build_site(d_data, d_dist, now_dt=self.ref_fresh_now)

            # 1) index.html 및 비교 페이지에 쿠팡 이미지와 구글/네이버 인증 메타 정상 렌더링
            idx_html = (d_dist / "index.html").read_text(encoding="utf-8")
            self.assertIn(
                '<meta name="google-site-verification" content="XBjAEtbPLKb8pktXP9uvykSAdaltGRDudEX-MAqrkoY">',
                idx_html,
            )
            self.assertIn(
                '<meta name="naver-site-verification" content="ec4c532d068598bab890d84b9408404f85526825">',
                idx_html,
            )
            self.assertTrue((d_dist / ".nojekyll").exists())

            inspector = PageInspector()
            inspector.feed(idx_html)
            self.assertGreaterEqual(len(inspector.images), 16)
            for img in inspector.images:
                self.assertEqual(img["referrerpolicy"], "no-referrer")
                self.assertEqual(img["loading"], "lazy")
                self.assertTrue(img["alt"].strip())

            # 2) 허용 도메인 외 외부 이미지 주입 시 G4 차단
            target_html = d_dist / "compare" / "hum-steam-400-vs-hum-evap-450.html"
            raw = target_html.read_text(encoding="utf-8")
            tampered = raw.replace(
                "</body>",
                '<img src="https://evil-tracker.example.com/pixel.png" alt="bad" loading="lazy" referrerpolicy="no-referrer"></body>',
            )
            target_html.write_text(tampered, encoding="utf-8")

            passed, errors, _ = run_compliance_gate(d_data, d_dist, now_dt=self.ref_fresh_now)
            self.assertFalse(passed)
            self.assertTrue(any("[G4]" in e and "evil-tracker.example.com" in e for e in errors), msg=errors)


if __name__ == "__main__":
    unittest.main()
