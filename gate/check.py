"""OntoCalc & Check CI 컴플라이언스 게이트 (G1~G4 하드 차단).

data/ 와 dist/ 를 전수 검사해 단 1건이라도 위반하면 exit 1 로 배포를 차단한다.
"""

from __future__ import annotations

import argparse
from datetime import datetime
from html.parser import HTMLParser
from itertools import combinations
import json
from pathlib import Path
import re
from typing import Any
from urllib.parse import urlparse

try:
    from engine.calculator import (
        KST,
        calculate_jeonse_to_wolse,
        estimate_monthly_electricity,
        is_price_fresh,
        parse_iso_datetime,
    )
except ImportError:
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from engine.calculator import (
        KST,
        calculate_jeonse_to_wolse,
        estimate_monthly_electricity,
        is_price_fresh,
        parse_iso_datetime,
    )

ROOT_DIR = Path(__file__).resolve().parent.parent

DEFAULT_FORBIDDEN_TERMS = [
    "최고",
    "최저가",
    "100%",
    "보장",
    "치료",
    "바이러스 99.9%",
    "호흡기 개선",
    "2027 확정",
    "무조건",
]

DISALLOWED_SHORTENER_DOMAINS = {
    "bit.ly",
    "tinyurl.com",
    "t.co",
    "han.gl",
    "me2.do",
    "goo.gl",
    "vo.la",
    "shorturl.at",
    "rebrand.ly",
    "is.gd",
}

TRUST_PAGES = [
    "about.html",
    "privacy.html",
    "terms.html",
    "disclaimer.html",
    "contact.html",
]

DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
URL_RE = re.compile(r"https://[^\s\"'<>]+")
VOID_TAGS = {
    "area",
    "base",
    "br",
    "col",
    "embed",
    "hr",
    "img",
    "input",
    "link",
    "meta",
    "param",
    "source",
    "track",
    "wbr",
}


class PageInspector(HTMLParser):
    """HTML DOM 구조, 링크, 이미지, 첫 가시 블록, 가격 슬롯, 날짜 입력, 가시 텍스트를 파싱."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.in_body = False
        self.body_depth = 0
        self.in_main = False
        self.main_depth = 0
        self.skip_text_depth = 0

        self.first_body_block: dict[str, Any] | None = None
        self._capturing_first_block = False
        self._first_block_depth = 0

        self.links: list[dict[str, str]] = []
        self.images: list[dict[str, str]] = []
        self.meta_tags: list[dict[str, str]] = []
        self.external_assets: list[str] = []
        self.date_inputs: list[dict[str, str]] = []
        self.price_slots: list[dict[str, Any]] = []
        self._active_price_slot: dict[str, Any] | None = None
        self._price_slot_depth = 0

        self.visible_text_chunks: list[str] = []
        self.main_text_chunks: list[str] = []
        self.payload_json_raw: str | None = None
        self._in_payload_script = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        t = tag.lower()
        is_void = t in VOID_TAGS

        if t == "meta":
            self.meta_tags.append(
                {
                    "name": attr_map.get("name", ""),
                    "content": attr_map.get("content", ""),
                }
            )

        if t in ("script", "style"):
            self.skip_text_depth += 1
            if t == "script" and attr_map.get("id") == "ontocalc-payload":
                self._in_payload_script = True
                self.payload_json_raw = ""
            src = attr_map.get("src", "")
            if src.startswith("http://") or src.startswith("https://"):
                self.external_assets.append(f"<script src={src}>")

        if t == "link":
            href = attr_map.get("href", "")
            rel_val = attr_map.get("rel", "").lower()
            if (href.startswith("http://") or href.startswith("https://")) and any(
                tok in rel_val for tok in ("stylesheet", "preload", "preconnect", "dns-prefetch", "modulepreload")
            ):
                self.external_assets.append(f"<link rel={rel_val} href={href}>")

        if t == "img":
            self.images.append(
                {
                    "src": attr_map.get("src", ""),
                    "alt": attr_map.get("alt", ""),
                    "loading": attr_map.get("loading", ""),
                    "referrerpolicy": attr_map.get("referrerpolicy", ""),
                }
            )

        if t == "body":
            self.in_body = True
            self.body_depth = 0
            return

        if self.in_body:
            if self.first_body_block is None and self.body_depth == 0 and t not in ("script", "style"):
                self.first_body_block = {
                    "tag": t,
                    "class": attr_map.get("class", ""),
                    "text_chunks": [],
                }
                if not is_void:
                    self._capturing_first_block = True
                    self._first_block_depth = 1
            elif self._capturing_first_block and not is_void:
                self._first_block_depth += 1
            if not is_void:
                self.body_depth += 1

        if t == "main":
            self.in_main = True
            self.main_depth = 1
        elif self.in_main and not is_void:
            self.main_depth += 1

        if t == "a":
            self.links.append(
                {
                    "href": attr_map.get("href", ""),
                    "rel": attr_map.get("rel", ""),
                    "data_affiliate": attr_map.get("data-affiliate", ""),
                }
            )

        if t == "input" and attr_map.get("type", "").lower() == "date":
            self.date_inputs.append(
                {
                    "id": attr_map.get("id", ""),
                    "min": attr_map.get("min", ""),
                    "max": attr_map.get("max", ""),
                }
            )

        if "data-product-price" in attr_map:
            slot = {
                "product_id": attr_map.get("data-product-price", ""),
                "rendered": attr_map.get("data-price-rendered", ""),
                "text_chunks": [],
            }
            self.price_slots.append(slot)
            if not is_void:
                self._active_price_slot = slot
                self._price_slot_depth = 1
        elif self._active_price_slot is not None and not is_void:
            self._price_slot_depth += 1

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in VOID_TAGS:
            return
        if t in ("script", "style"):
            self.skip_text_depth = max(0, self.skip_text_depth - 1)
            if t == "script" and self._in_payload_script:
                self._in_payload_script = False

        if self._active_price_slot is not None:
            self._price_slot_depth -= 1
            if self._price_slot_depth <= 0:
                self._active_price_slot = None

        if self.in_main:
            self.main_depth -= 1
            if self.main_depth <= 0 or t == "main":
                self.in_main = False

        if self.in_body:
            if t == "body":
                self.in_body = False
                self._capturing_first_block = False
            else:
                self.body_depth = max(0, self.body_depth - 1)
                if self._capturing_first_block:
                    self._first_block_depth -= 1
                    if self._first_block_depth <= 0:
                        self._capturing_first_block = False

    def handle_data(self, data: str) -> None:
        if self._in_payload_script and self.payload_json_raw is not None:
            self.payload_json_raw += data
        if self.skip_text_depth > 0:
            return
        if self.in_body:
            self.visible_text_chunks.append(data)
        if self.in_main:
            self.main_text_chunks.append(data)
        if self._capturing_first_block and self.first_body_block is not None:
            self.first_body_block["text_chunks"].append(data)
        if self._active_price_slot is not None:
            self._active_price_slot["text_chunks"].append(data)

    @property
    def visible_text(self) -> str:
        return " ".join(" ".join(self.visible_text_chunks).split())

    @property
    def main_text(self) -> str:
        return " ".join(" ".join(self.main_text_chunks).split())


def host_matches_domain(hostname: str, domains: list[str] | set[str]) -> bool:
    h = hostname.lower().strip()
    for d in domains:
        dl = d.lower().strip()
        if h == dl or h.endswith("." + dl):
            return True
    return False


def text_ngrams(text: str, n: int = 3) -> set[str]:
    tokens = re.findall(r"[가-힣a-zA-Z0-9]+", text.lower())
    if len(tokens) < n:
        return set(tokens)
    return {" ".join(tokens[i : i + n]) for i in range(len(tokens) - n + 1)}


def jaccard_similarity(a: set[str], b: set[str]) -> float:
    if not a and not b:
        return 1.0
    union = a | b
    if not union:
        return 0.0
    return len(a & b) / len(union)


def run_compliance_gate(
    data_dir: Path,
    dist_dir: Path,
    now_dt: datetime | None = None,
    max_pair_similarity: float = 0.85,
) -> tuple[bool, list[str], dict[str, Any]]:
    """전체 G1~G4 컴플라이언스 검사 수행. (passed, errors, summary) 반환."""
    ref_now = now_dt if now_dt is not None else datetime.now(KST)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=KST)

    errors: list[str] = []
    config = json.loads((data_dir / "config.json").read_text(encoding="utf-8"))
    rules = json.loads((data_dir / "rules.json").read_text(encoding="utf-8"))
    products = json.loads((data_dir / "products.json").read_text(encoding="utf-8"))
    products_by_id = {p["id"]: p for p in products}

    allowed_domains: list[str] = list(config.get("allowed_affiliate_domains", []))
    allowed_image_domains: list[str] = list(config.get("allowed_image_domains", []))
    monetization_enabled = bool(config.get("monetization_enabled", False))
    ftc_text = str(config["ftc_disclosure_text"]).strip()
    max_age_hours = float(config["price_max_age_hours"])
    forbidden_terms = sorted(set(DEFAULT_FORBIDDEN_TERMS) | set(config.get("forbidden_terms", [])))

    if not dist_dir.exists():
        return False, [f"[G4] dist 디렉터리가 존재하지 않습니다: {dist_dir}"], {}

    html_files = sorted(dist_dir.rglob("*.html"))
    if not html_files:
        return False, ["[G4] dist 내에 생성된 HTML 파일이 없습니다."], {}

    # ------------------------------------------------------------------
    # G3 (데이터 계층 금지어 전수 검사)
    # ------------------------------------------------------------------
    for data_file in ("products.json", "rules.json"):
        raw = (data_dir / data_file).read_text(encoding="utf-8")
        for term in forbidden_terms:
            if term in raw:
                errors.append(f"[G3] data/{data_file} 에 금지어 '{term}' 포함")

    # ------------------------------------------------------------------
    # G1, G2, G3, G4(HTML 전수 검사)
    # ------------------------------------------------------------------
    compare_main_ngrams: dict[str, set[str]] = {}
    sponsored_link_total = 0

    for html_path in html_files:
        rel_path = html_path.relative_to(dist_dir).as_posix()
        content = html_path.read_text(encoding="utf-8")
        inspector = PageInspector()
        inspector.feed(content)

        # 외부 CDN 금지 (<script>/<link> 0건 하드 차단)
        for asset in inspector.external_assets:
            errors.append(f"[G4] {rel_path}: 외부 CDN 자산 감지 -> {asset}")

        # 외부 이미지 화이트리스트 검사 (allowed_image_domains 만 허용)
        for img in inspector.images:
            src = img["src"].strip()
            if src.startswith("http://") or src.startswith("https://"):
                parsed_img = urlparse(src)
                img_host = (parsed_img.hostname or "").lower()
                if parsed_img.scheme != "https" or not img_host or not host_matches_domain(img_host, allowed_image_domains):
                    errors.append(
                        f"[G4] {rel_path}: 허용 이미지 도메인({allowed_image_domains}) 외 외부 이미지 차단 -> {src}"
                    )
            if img["referrerpolicy"].lower() != "no-referrer":
                errors.append(f"[G4] {rel_path}: <img> referrerpolicy='no-referrer' 누락 -> {src}")
            if img["loading"].lower() != "lazy":
                errors.append(f"[G4] {rel_path}: <img> loading='lazy' 누락 -> {src}")
            if not img["alt"].strip():
                errors.append(f"[G4] {rel_path}: <img> alt 속성 누락 -> {src}")

        # 날짜 입력 가드레일 검사
        for din in inspector.date_inputs:
            if din["min"] != "1900-01-01" or din["max"] != "2099-12-31":
                errors.append(
                    f"[G4] {rel_path}: <input type='date' id='{din['id']}'> "
                    f"min/max 가드레일 누락 (min={din['min']}, max={din['max']})"
                )

        # G3: HTML 가시 텍스트 금지어 검사
        vis_text = inspector.visible_text
        for term in forbidden_terms:
            if term in vis_text:
                errors.append(f"[G3] {rel_path}: 금지어 '{term}' 발견")

        # G1: 링크 및 공정위 고지 검사
        page_has_affiliate = False
        for link in inspector.links:
            href = link["href"].strip()
            rel_tokens = {r.lower() for r in link["rel"].split() if r.strip()}
            is_data_aff = link["data_affiliate"].lower() == "true"
            has_sponsored = "sponsored" in rel_tokens

            parsed = urlparse(href)
            host = (parsed.hostname or "").lower()

            if host and host_matches_domain(host, DISALLOWED_SHORTENER_DOMAINS):
                errors.append(f"[G1] {rel_path}: 허용되지 않은 단축 URL 도메인 차단 -> {href}")

            is_allowed_aff_host = bool(host) and host_matches_domain(host, allowed_domains)
            is_aff_link = is_data_aff or has_sponsored or is_allowed_aff_host

            if is_aff_link:
                page_has_affiliate = True
                sponsored_link_total += 1
                if not monetization_enabled:
                    errors.append(f"[G1/G4] {rel_path}: monetization_enabled=false 상태에서 제휴 링크 발견 -> {href}")
                if not has_sponsored:
                    errors.append(f"[G1] {rel_path}: 제휴 링크에 rel='sponsored' 누락 -> {href}")
                if not is_allowed_aff_host:
                    errors.append(f"[G1] {rel_path}: 허용 도메인({allowed_domains}) 외 제휴 링크 -> {href}")

        if page_has_affiliate:
            fb = inspector.first_body_block
            if fb is None:
                errors.append(f"[G1] {rel_path}: <body> 첫 주요 블록이 없어 공정위 고지를 확인할 수 없음")
            else:
                fb_classes = fb["class"].split()
                fb_text = " ".join(" ".join(fb["text_chunks"]).split())
                if "ftc-notice" not in fb_classes:
                    errors.append(
                        f"[G1] {rel_path}: 활성 제휴 링크가 있으나 <body> 첫 번째 주요 블록이 ftc-notice 가 아님 "
                        f"(실제: <{fb['tag']} class='{fb['class']}'>)"
                    )
                if ftc_text not in fb_text:
                    errors.append(f"[G1] {rel_path}: <body> 최상단 ftc-notice 에 공정위 고지 문구 누락")

        # G2: 가격 24시간 만료 통제
        for slot in inspector.price_slots:
            pid = slot["product_id"]
            if pid not in products_by_id:
                continue
            prod = products_by_id[pid]
            fresh = is_price_fresh(prod["price_checked_at"], max_age_hours, now_dt=ref_now)
            slot_text = " ".join(" ".join(slot["text_chunks"]).split())
            price_str = f"{int(prod['price_krw']):,}원"

            if not fresh:
                if slot["rendered"].lower() == "true":
                    errors.append(f"[G2] {rel_path}: 만료 가격({pid})이 data-price-rendered='true' 로 노출됨")
                if price_str in slot_text:
                    errors.append(f"[G2] {rel_path}: 만료 가격({pid}: {price_str})이 가격 영역에 렌더링됨")

        # JS payload 내 만료 가격 마스킹 여부 검증
        if inspector.payload_json_raw:
            try:
                payload = json.loads(inspector.payload_json_raw)
                for key in ("prod_a", "prod_b"):
                    p_obj = payload.get(key)
                    if isinstance(p_obj, dict) and p_obj.get("id") in products_by_id:
                        orig = products_by_id[p_obj["id"]]
                        if not is_price_fresh(orig["price_checked_at"], max_age_hours, now_dt=ref_now):
                            if p_obj.get("price_krw") is not None:
                                errors.append(f"[G2] {rel_path}: 만료 가격({orig['id']})이 JS payload에 노출됨")
            except json.JSONDecodeError as exc:
                errors.append(f"[G4] {rel_path}: ontocalc-payload JSON 파싱 실패 ({exc})")

        # G4: 비교/계산 페이지 출처 URL 및 확인일(YYYY-MM-DD) 존재 확인
        if rel_path.startswith("compare/") or rel_path.startswith("calc/"):
            if not URL_RE.search(content):
                errors.append(f"[G4] {rel_path}: 출처 URL(https://...) 누락")
            if not DATE_RE.search(vis_text):
                errors.append(f"[G4] {rel_path}: 확인일(YYYY-MM-DD) 표기 누락")

        if rel_path.startswith("compare/"):
            compare_main_ngrams[rel_path] = text_ngrams(inspector.main_text, n=3)

    # ------------------------------------------------------------------
    # G4: 데이터 출처·확인일 검사
    # ------------------------------------------------------------------
    for idx, prod in enumerate(products):
        if not str(prod.get("source_url", "")).startswith("https://"):
            errors.append(f"[G4] products.json[{idx}]({prod.get('id')}): source_url(https://) 누락")
        if not DATE_RE.fullmatch(str(prod.get("checked_date", ""))):
            errors.append(f"[G4] products.json[{idx}]({prod.get('id')}): checked_date YYYY-MM-DD 형식 위반")
        img_url = str(prod.get("image_url", "")).strip()
        if img_url:
            parsed_img = urlparse(img_url)
            img_host = (parsed_img.hostname or "").lower()
            if parsed_img.scheme != "https" or not img_host or not host_matches_domain(img_host, allowed_image_domains):
                errors.append(
                    f"[G4] products.json[{idx}]({prod.get('id')}): 허용 도메인 외 image_url 차단 -> {img_url}"
                )
    if not DATE_RE.fullmatch(str(rules.get("effective_date", ""))):
        errors.append("[G4] rules.json: effective_date YYYY-MM-DD 형식 위반")

    # ------------------------------------------------------------------
    # G4: Python 계산 골든 케이스 100% 일치 검증
    # ------------------------------------------------------------------
    g1 = estimate_monthly_electricity(380, 8, 30, 214.6, rules)
    if g1["monthly_kwh"] != 91.2 or g1["monthly_bill_krw"] != 23705:
        errors.append(
            f"[G4] 골든 케이스 #1 불일치: expected (91.2 kWh, 23705원), got ({g1['monthly_kwh']}, {g1['monthly_bill_krw']})"
        )

    g2 = estimate_monthly_electricity(14, 10, 30, 214.6, rules)
    if g2["monthly_kwh"] != 4.2 or g2["monthly_bill_krw"] != 1092:
        errors.append(
            f"[G4] 골든 케이스 #2 불일치: expected (4.2 kWh, 1092원), got ({g2['monthly_kwh']}, {g2['monthly_bill_krw']})"
        )

    g3 = calculate_jeonse_to_wolse(300_000_000, 100_000_000, 3.0, rules)
    if g3["legal_max_rate_percent"] != 5.0 or g3["monthly_rent_krw"] != 833333:
        errors.append(
            f"[G4] 골든 케이스 #3(전월세) 불일치: expected (5.0%, 833333원), "
            f"got ({g3['legal_max_rate_percent']}%, {g3['monthly_rent_krw']}원)"
        )

    # ------------------------------------------------------------------
    # G4: 필수 신뢰 페이지 5종 + SEO 파일 존재 검사
    # ------------------------------------------------------------------
    for req_file in TRUST_PAGES + ["index.html", "calc/jeonse-wolse.html", "sitemap.xml", "robots.txt", "build-manifest.json"]:
        if not (dist_dir / req_file).exists():
            errors.append(f"[G4] 필수 파일 누락: dist/{req_file}")

    if (dist_dir / "sitemap.xml").exists():
        sitemap_text = (dist_dir / "sitemap.xml").read_text(encoding="utf-8")
        for html_path in html_files:
            rel_path = html_path.relative_to(dist_dir).as_posix()
            if rel_path not in sitemap_text:
                errors.append(f"[G4] sitemap.xml 에 페이지 누락: {rel_path}")

    # ------------------------------------------------------------------
    # G4: 비교 페이지 간 과도한 중복 검사 (3-gram Jaccard)
    # ------------------------------------------------------------------
    max_observed_sim = 0.0
    max_sim_pair = ""
    for (p1, g_a), (p2, g_b) in combinations(sorted(compare_main_ngrams.items()), 2):
        sim = jaccard_similarity(g_a, g_b)
        if sim > max_observed_sim:
            max_observed_sim = sim
            max_sim_pair = f"{p1} <-> {p2}"
        if sim > max_pair_similarity:
            errors.append(
                f"[G4] 페이지 중복 임계치({max_pair_similarity:.2f}) 초과: "
                f"{p1} <-> {p2} (유사도 {sim:.3f})"
            )

    summary = {
        "checked_html_files": len(html_files),
        "compare_pages": len(compare_main_ngrams),
        "sponsored_links": sponsored_link_total,
        "monetization_enabled": monetization_enabled,
        "max_pair_similarity": round(max_observed_sim, 3),
        "max_sim_pair": max_sim_pair,
        "error_count": len(errors),
    }
    return len(errors) == 0, errors, summary


def main() -> int:
    parser = argparse.ArgumentParser(description="OntoCalc & Check CI 컴플라이언스 게이트")
    parser.add_argument("--data-dir", type=Path, default=ROOT_DIR / "data")
    parser.add_argument("--dist-dir", type=Path, default=ROOT_DIR / "dist")
    parser.add_argument("--now", type=str, default=None, help="기준 시각(ISO-8601)")
    args = parser.parse_args()

    now_dt = parse_iso_datetime(args.now) if args.now else None
    passed, errors, summary = run_compliance_gate(
        data_dir=args.data_dir,
        dist_dir=args.dist_dir,
        now_dt=now_dt,
    )
    if passed:
        print(
            f"[GATE PASS] html={summary['checked_html_files']} "
            f"compare={summary['compare_pages']} "
            f"sponsored={summary['sponsored_links']} "
            f"max_sim={summary['max_pair_similarity']} ({summary['max_sim_pair']})"
        )
        return 0

    print(f"[GATE FAIL] 총 {len(errors)}건 위반 감지 — 배포를 차단합니다.")
    for err in errors:
        print(f"  - {err}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
