# OntoCalc & Check 무인 수익 엔진 1회 연결 런북

- 기준일: `2026-12-11`
- 운영 비용: 서버비 `₩0` (Cloudflare Pages 무료 티어 + GitHub Actions) · API비 `₩0` (Python 표준 라이브러리 전용, 외부 LLM/CDN 호출 0건)
- 배포 정책: `engine/builder.py` → `gate/check.py` (G1~G4 하드 차단) 통과 시에만 자동 배포

---

## 1. 최초 1회 연결 체크리스트 (GitHub + Cloudflare Pages, ₩0)

1. **신규 GitHub 저장소 생성 및 푸시**
   - `ontocalc/` 디렉터리를 독립 Git 저장소 루트로 초기화해 `main` 브랜치에 푸시합니다.
   ```powershell
   cd <로컬-ontocalc-폴더>
   git init -b main
   git add .
   git commit -m "init: OntoCalc & Check v1"
   git remote add origin https://github.com/<본인-계정>/ontocalc.git
   git push -u origin main
   ```
2. **Cloudflare Pages 프로젝트 생성 (무료 ₩0)**
   - Cloudflare 대시보드 → `Workers & Pages` → `Create` → `Pages` → 프로젝트명 `ontocalc` 생성(기본 도메인 `https://ontocalc.pages.dev`).
   - `My Profile` → `API Tokens` → `Cloudflare Pages: Edit` 권한 토큰 발급(키 값은 코드나 문서에 절대 커밋 금지).
3. **GitHub Repository Secrets / Variables 등록**
   - 저장소 `Settings` → `Secrets and variables` → `Actions`:
     - Secret `CLOUDFLARE_API_TOKEN`: 위에서 발급한 토큰
     - Secret `CLOUDFLARE_ACCOUNT_ID`: Cloudflare 계정 ID
     - Variable `CF_PAGES_PROJECT`: `ontocalc` (도메인 변경 시 `data/config.json`의 `base_url`도 함께 수정)
4. **무인 스케줄 동작 확인**
   - GitHub `Actions` 탭 → `Daily OntoCalc Build, Gate & Deploy` → `Run workflow` 1회 수동 실행으로 빌드·게이트·배포 연동을 확인합니다.
   - 이후 매일 **04:00 KST (`cron: '0 19 * * *'`)**에 자동 재빌드·가격 24시간 만료 체크·컴플라이언스 게이트 검증 후 자동 배포됩니다.

---

## 2. 쿠팡 파트너스 승인 및 제휴 링크 활성화 (최초 1회)

1. **쿠팡 파트너스 가입 및 사이트 등록**
   - 배포된 주소(`https://ontocalc.pages.dev`)를 활동 채널로 등록합니다.
   - 승인 전에는 `data/products.json`의 `affiliate_url`이 모두 `null`로 유지되며, 버튼은 안전한 비활성 상태로 렌더링됩니다(가짜 링크 삽입 금지).
2. **승인 링크 반영 방법**
   - 쿠팡 파트너스에서 발급된 공식 단축 링크(`https://link.coupang.com/...` 또는 `https://coupa.ng/...`)만 `data/products.json`의 해당 제품 `affiliate_url` 필드에 붙여넣습니다.
   - 가격 확인 시점(`price_checked_at`, ISO-8601 KST)과 `checked_date`(`YYYY-MM-DD`)를 최신화하고 커밋·푸시하면 다음 빌드에서 자동으로:
     - 페이지 최상단 `<body>` 첫 블록에 공정위 문구(`<div class="ftc-notice">`) 자동 삽입
     - `rel="sponsored noopener noreferrer"` 자동 적용
     - G1~G4 게이트 검증 통과 시 자동 배포
3. **긴급 중지 스위치 (Kill Switch)**
   - 정책 변경이나 점검이 필요할 때 `data/config.json`의 `"monetization_enabled": false`로 변경 후 푸시하면, 모든 제휴 링크(`rel="sponsored"`)와 제휴 버튼이 즉시 0건으로 비활성화됩니다.

---

## 3. 초기 2주 시드 배포 체크리스트 (Day 1 ~ Day 14)

### 3-1. 검색엔진 색인 등록 (Day 1)
- [ ] **Google Search Console**: `https://ontocalc.pages.dev` 속성 등록 → `sitemap.xml` 제출
- [ ] **네이버 서치어드바이저**: 웹마스터 도구 사이트 등록 → `robots.txt` 검증 → `sitemap.xml` 제출

### 3-2. 정보성 시드 글 6~10편 배포 가이드 (Day 2 ~ Day 10)
- 과장·단정 표현 금지, 실제 전기요금·3년 TCO·전월세 전환 계산 결과를 캡처/요약하고 계산기 링크를 자연스럽게 연결합니다.
- 권장 주제 예시(8편):
  1. 가열식(380W) vs 자연기화식(14W) 가습기 12월 한 달 전기요금·3년 유지비 계산 비교
  2. 가열식 vs 초음파식 가습기, 필터비 0원이 정말 더 저렴할까? (손익분기 개월 수 계산)
  3. 자연기화식 vs 복합식 가습기 3년 총소유비용(TCO) 시뮬레이션
  4. 원룸·거실 공기청정기 40㎡ vs 60㎡, 1년 전기세와 필터값 실제 차이
  5. 600W 카본히터 vs 1200W PTC 온풍기, 누진 구간별 월 전기요금 차이
  6. 전세 3억 → 반전세 보증금 1억 전환 시 법정 전환율 상한 초과 여부 체크법
  7. 월세 80만원을 전세로 환산하면 얼마일까? (전세대출 금리 비교 기준)
  8. 겨울철 가전 3종(가습기·공청기·히터) 동시 사용 시 월 전력량 계산표

---

## 4. Day 14 Kill Criteria (14일차 계속/피벗/중단 판단 기준)

| 구분 | 지표 (Day 14 누적 기준) | 유지·확장 (Scale) | 보완·피벗 (Iterate) | 중단·전환 (Kill) |
| :--- | :--- | :--- | :--- | :--- |
| 색인 | 검색엔진 색인 페이지 수 | 10페이지 이상 | 4~9페이지 | 3페이지 이하(기술 점검) |
| 유입 | 일평균 순방문자(UV) | 50명 이상 | 15~49명 | 14명 이하 |
| 참여 | 계산기 슬라이더/입력 상호작용률 | 25% 이상 | 10~24% | 10% 미만 |
| 전환 | 제휴 클릭률(CTR) 또는 PDF 대기 등록 | CTR 3% 이상 또는 대기 10건+ | CTR 1~2.9% | CTR 1% 미만 및 대기 0건 |
| 컴플라이언스 | G1~G4 게이트 위반 / 외부 클레임 | 0건 | 경미한 단가 갱신 지연 | 정책 경고 1건 이상 시 즉시 `monetization_enabled=false` |

---

## 5. 로컬 실행 및 미리보기 명령어

```powershell
cd <로컬-ontocalc-폴더>
python engine/builder.py
python gate/check.py
python -m unittest discover -s tests -v
python -m http.server 8080 -d dist
```
브라우저에서 `http://127.0.0.1:8080` 으로 접속해 즉시 확인할 수 있습니다.
