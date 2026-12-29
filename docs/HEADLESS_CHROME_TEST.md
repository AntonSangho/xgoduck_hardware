# 헤드리스 Chrome 상품 페이지 읽기 시험

데몬 작업 환경에서 헤드리스 Chrome으로 JavaScript 상품 페이지를 읽을 수 있는지 확인한 기록입니다.
관련 이슈: #15 (이 시험), #12 (curl 등으로는 가격·재고·판매자를 읽지 못한 조사)

- 시험 날짜: 2026-12-29
- 대상 페이지: https://ko.aliexpress.com/item/1005013879036328.html
- 접속 횟수: 1회 (재시도 없음)

## 결과: 성공

Chrome이 정상 실행되어 JavaScript로 그려진 상품 페이지의 DOM을 가져왔습니다.
상품명, 가격, 재고, 판매 스토어 이름을 모두 Chrome 출력(`--dump-dom`)에서 읽었습니다.

## 실행 정보

| 항목 | 내용 |
|------|------|
| Chrome 버전 | Google Chrome 159.0.8154.112 |
| 종료 코드 | 0 (`timeout` 90초 안에 종료) |
| 로그인 | 안 함 |
| 프로필 | 임시 프로필 (시험 후 삭제) |
| `--no-sandbox` | 사용 안 함 |

실행한 명령 (임시 디렉터리 경로는 `$(mktemp -d)`로 표기):

```bash
timeout 90 google-chrome --headless=new --disable-gpu --no-first-run \
  --user-data-dir="$(mktemp -d)" --lang=ko-KR --virtual-time-budget=20000 \
  --dump-dom 'https://ko.aliexpress.com/item/1005013879036328.html'
```

버전 확인은 `google-chrome --version`으로 했습니다.

## 읽은 값

모든 값은 Chrome이 출력한 DOM에서만 읽었습니다. DOM 문자열은 일부만 발췌했습니다.

| 항목 | 읽은 값 | DOM 문자열 일부 |
|------|---------|-----------------|
| 상품명 | XGO-Duck 오디오 및 비전 확장 키트, 1080P 카메라, 듀얼 스피커, 마이크, 보조 조명, 양족 로봇 DIY용 VL53L5CX 8x8 멀티존 ToF | `<h1 data-pl="product-title" ...>XGO-Duck 오디오 및 비전 확장 키트, ...` |
| 가격 | ₩131,400 (페이지에 처음 표시된 현재가) | `<span class="price-kr--current--NhhwBO1" ...>₩131,400</span>` |
| 재고 | 재고수량 97 | `<div class="quantity--info--..."><div><span>재고수량 97</span>` |
| 판매 스토어 이름 | VigorTech Store | `<a ... data-pl="store-name">VigorTech Store</a>` |

참고:

- 가격은 페이지에 표시된 현재가입니다. 옵션(SKU)별 가격과 재고는 이 시험에서 구분해 확인하지 않았으므로, 옵션별 값은 **확인 필요**입니다.
- 재고 `97`은 페이지가 처음 선택한 옵션 기준으로 보이는 값이며, 어떤 옵션인지는 **확인 필요**입니다.
- DOM에는 `₩13,350`, `₩129,455` 같은 다른 금액 문자열도 있습니다. 다른 옵션 또는 관련 상품의 가격으로 보이지만, 무엇의 가격인지는 **확인 필요**입니다.

## 봇 확인 화면

나오지 않았습니다.

- 출력된 DOM은 일반 상품 페이지(제목, 가격, 수량, 판매자 영역 포함)였고, 캡차나 슬라이드 확인 화면은 없었습니다.
- 페이지 스크립트에 `baxiaCommon.js`, `baxia-entry` 같은 봇 방어 스크립트 주소와 `J_MIDDLEWARE_FRAME_WIDGET` 문자열이 들어 있었습니다. 이는 스크립트 코드일 뿐 확인 화면이 표시된 것은 아닙니다.
- `x5sec` 문자열은 없었습니다.
- 캡차를 풀거나 우회하려는 시도는 하지 않았습니다.

## 실패 시 오류 메시지와 막힌 단계

실패하지 않았으므로 막힌 단계는 없습니다.

stderr에는 `Failed to connect to the bus: Could not parse server address` 형태의 dbus 연결 오류 메시지가 반복되었습니다. 데스크톱 환경이 없는 서버에서 나오는 메시지로, 실행 결과(종료 코드 0, DOM 출력)에는 영향이 없었습니다.

## 기타

- 원본 HTML(DOM 덤프)은 커밋하지 않았습니다. 이 문서의 발췌 문자열만 남겼습니다.
- 임시 프로필, DOM 덤프, stderr 로그가 있던 임시 디렉터리는 시험 후 삭제했습니다.
- curl, 웹 검색 등 다른 방법으로 값을 채우지 않았습니다.
- 장바구니, 주문, 판매자 문의는 하지 않았습니다.
