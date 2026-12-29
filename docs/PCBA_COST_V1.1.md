# 확장보드 V1.1 직접 제작 부품비 조사와 Luwu 구매 대비 손익분기

[프로젝트](../readme.md) · [PCBA 주문 준비](PCBA_ORDER_V1.1.md) · [V5 구매 목록과 가격 비교](PURCHASE_V5.md) · [헤드리스 Chrome 시험](HEADLESS_CHROME_TEST.md) · 이슈 #10 · 이슈 #18

이 문서는 확장보드 V1.1을 직접 만드는 것이 Luwu 스토어에서 사는 것(25 USD ≈ 33,465원, [PURCHASE_V5.md](PURCHASE_V5.md) 4.2절)보다 싸지는 수량을 확인하기 위한 조사 기록입니다. [PCBA_ORDER_V1.1.md](PCBA_ORDER_V1.1.md)에서 "확인 필요"로 남은 부품 단가를 채웠습니다. 기준일은 **2026-12-29**입니다.

> **이 문서가 하지 않는 것**
> - 견적, 파일 업로드, 로그인, 장바구니, 주문, 업체 문의는 **하지 않았습니다.**
> - 봇 확인 화면이 나온 사이트는 우회하지 않고 그 사이트의 조사를 멈췄습니다([2절](#2-열어-본-페이지와-막힌-페이지)).
> - 같은 URL을 두 번 열지 않았고, `--no-sandbox`를 쓰지 않았으며, 도구를 설치하지 않았습니다.
> - 가정값으로 채운 가격은 없습니다. 열어 본 페이지에서 읽지 못한 값은 **확인 필요**, 형번이 없는 부품은 **미확인**입니다.
> - 회로·BOM·기존 파일은 고치지 않았습니다. `PCBA/order/V1.1/ArduinoUnoQV1.1_BOM.csv`는 읽기만 했습니다.

## 0. 결론

1. **부품비는 일부만 확인한 최소값입니다.** BOM 39줄(부품 70개) 중 37줄(부품 67개)만 가격을 읽었습니다. C12(15µF/16V, 0805)는 가격을 읽지 못해 **확인 필요**, D3·D4(`LED/R`)는 형번이 없어 **미확인**이고, 둘 다 합계에서 **빠졌습니다.**
2. 확인한 부품만의 장당 부품비(최소 구매 수량 때문에 남는 부품값 포함)는 5장 **19,160원**, 10장 **17,210원**, 30장 **15,873원**입니다. 이는 Luwu 가격 33,465원의 약 57%, 51%, 47%입니다.
3. **PCB 제작비(4층), 조립 접합부당 요금, 배송비는 공개 페이지에서 읽지 못해 확인 필요**입니다. 공개 페이지에서 읽은 JLCPCB 조립 고정비(셋업·스텐실)만 반영했습니다.
4. 장당 비용이 확인된 부분만으로는 33,465원 미만이므로 "직접 제작이 더 싸지지 않음"이라고 **결론낼 수 없습니다.** 손익분기 수량도 **하한**만 계산했고, 확인하지 못한 비용이 들어오면 커집니다([7절](#7-손익분기-수량)). 확정하려면 업로드·로그인이 필요한 견적이 필요합니다(이슈 #18의 범위 밖).

## 1. 근거 표기와 환율

| 표기 | 뜻 |
| --- | --- |
| **[웹 2026-12-29]** | 그 날짜에 연 공개 페이지에서 읽은 값. URL을 함께 적음 |
| **[레포]** | 이 레포의 파일에 적힌 값 |
| **[계산]** | 위 값으로 계산한 값. 계산식은 [8절](#8-검산)에 있음 |
| **[선택: …]** | BOM에 값·패키지만 있어, 열어 본 페이지에서 값·패키지(·내압·허용오차)가 일치함을 읽은 구체적 형번을 고른 것. BOM이 그 형번을 지정한 것은 아님 |
| **확인 필요** | 열어 본 페이지에서 읽지 못한 값. 추정하지 않음 |
| **미확인** | 형번이 없거나 일치하는 후보를 찾지 못한 부품. 합계에서 뺌 |

- **환율:** 1 USD = 1,338.60 KRW (open.er-api.com, 2026-12-29 00:02 UTC 갱신분). [PURCHASE_V5.md](PURCHASE_V5.md) 1절의 값을 그대로 썼습니다. [레포]
- **Luwu 확장보드 V1.1 단품:** 25.00 USD × 1,338.60 = **33,465원**(1장, 배송비·관세·부가세 별도, 이 세 가지는 확인 필요). [PURCHASE_V5.md](PURCHASE_V5.md) 4.2절 [레포]
- 부품 가격은 디바이스마트 페이지가 **원화로 표시한 값**이라 환율을 쓰지 않았습니다. 이 값이 부가세를 포함하는지, 배송비가 얼마인지는 페이지에서 읽지 못해 **확인 필요**입니다.
- JLCPCB 요금은 USD로 표시되어 위 환율로 원화로 바꿨습니다(참고용, 원 단위 반올림).

## 2. 열어 본 페이지와 막힌 페이지

모든 URL은 한 번씩만 열었습니다(재시도 없음). JavaScript로 그려지는 페이지는 [HEADLESS_CHROME_TEST.md](HEADLESS_CHROME_TEST.md)의 방식(설치된 Google Chrome 헤드리스, 임시 프로필, `--no-sandbox` 없음)으로 읽었고, 로그인은 하지 않았습니다. 열어 본 URL은 모두 49개입니다.

| 사이트 | 결과 | 사용 여부 |
| --- | --- | --- |
| LCSC (`lcsc.com/search?q=QMI8658A`) | **Access Denied**(Akamai 차단 화면). 우회하지 않고 멈춤 | 가격을 읽지 못함 |
| Digi-Key (`digikey.com`, 검색 1회) | Cloudflare **보안 확인(봇 확인) 화면**. 우회하지 않고 멈춤 | 가격을 읽지 못함 |
| Mouser (`mouser.com`, 검색 1회) | **Access to this page has been denied**(자동화 도구 차단 화면). 우회하지 않고 멈춤 | 가격을 읽지 못함 |
| 디바이스마트 검색 (`devicemart.co.kr/goods/search?search_text=…`) | 열림. 검색 결과 페이지 아래에 **LCSC·Mouser·Digi-Key·Element14의 실시간 재고 패널**이 표시됨("디바이스마트는 … 공식 리셀러입니다"). 패널의 형번, 재고, 최소구매, 원화 가격을 읽음 | **부품 가격의 출처** (3절의 링크) |
| 디바이스마트 검색, 잘못된 검색어 이름(`searchValue`) 1회 | 결과 0건(검색어가 적용되지 않음) | 쓰지 않음 |
| 이레파츠 검색 1회 | 404 Not Found | 쓰지 않음 |
| JLCPCB [PCB Assembly Cost](https://jlcpcb.com/help/article/pcb-assembly-price) (페이지 표기: Last updated on Oct 22, 2026) | 열림. 요금표를 읽음 | [6절](#6-pcb-제작비조립비셋업비배송비) |
| JLCPCB [PCB Assembly](https://jlcpcb.com/pcb-assembly) | 열림. 조립 능력 안내와 시작가 문구를 읽음 | [6절](#6-pcb-제작비조립비셋업비배송비) |
| PCBWay [PCB Assembly](https://www.pcbway.com/pcb-assembly.html) | 열림. 시작가 문구를 읽음. 요금표는 없음 | [6절](#6-pcb-제작비조립비셋업비배송비) |

디바이스마트 패널의 가격은 **디바이스마트가 원화로 판매하는 값**이며 LCSC·Mouser·Digi-Key 사이트의 원래 가격이 아닙니다. 조립 업체(JLCPCB 등)가 같은 부품을 쓸 때의 값과도 다를 수 있습니다. 가격은 10원 단위로 표시되어 있어 저가 부품은 반올림 오차가 큽니다. 행을 고르는 규칙은 4.1절에 있습니다.

## 3. BOM 39줄 가격표

출처 BOM: `PCBA/order/V1.1/ArduinoUnoQV1.1_BOM.csv` (39줄, 부품 70개) [레포]. 줄 번호는 그 파일의 순서입니다. 아래 표는 4절의 계산에서 **선택된 모든 행**입니다(한 줄에서 수량에 따라 선택 행이 바뀌면 여러 행). 선택되지 않은 같은 형번의 다른 행은 생략했습니다. "구간"은 같은 행에서 페이지가 함께 보여 준 최소구매별 단가입니다(없으면 그 행만 표시). 모든 확인일은 2026-12-29입니다. 재고는 확인 시점에 표시된 값입니다.

| 행 | 줄 | 지정자 | 장당 | 형번 · 제조사/설명(페이지 표기) | 판매처 패널 | 재고 | 최소구매 | 단가(원) | 구간 | 링크 | 비고 |
| --- | --- | --- | ---: | --- | --- | ---: | ---: | ---: | --- | --- | --- |
| 1A | 1 | C1, C14 | 2 | `CL10A105KA8NNNC` Samsung Electro-Mechanics 1uF ±10% 25V Ceramic Capacitor X5R 0603 | LCSC | 5,809,820 | 10 | 40 | 10개~ 40원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=CL10A105KA8NNNC) | [선택: 값·패키지 일치 후보] 25V X5R. 4.3절 #5의 X7R 설명과 재질이 다를 수 있음 |
| 2A | 2 | C2, C5, C6, C8, C9, C11, C13, C16, C19 | 9 | `CL10B104KA8NNNC` Samsung Electro-Mechanics 100nF ±10% 25V Ceramic Capacitor X7R 0603 | LCSC | 518,300 | 100 | 20 | 100개~ 20원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=CL10B104KA8NNNC) | [선택: 값·패키지 일치 후보] 25V X7R |
| 3A | 3 | C3 | 1 | `CL10B224KA8NNNC` Samsung Electro-Mechanics CAP CER 0.22UF 25V X7R 0603 | Digi-Key | 174,353 | 1 | 160 | 1개~ 160원 / 4,000개~ 20원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=CL10B224KA8NNNC) | [선택: 값·패키지 일치 후보] 25V X7R |
| 3B | 3 | C3 | 1 | `CL10B224KA8NNNC` Samsung Electro-Mechanics 220nF ±10% 25V Ceramic Capacitor X7R 0603 | LCSC | 414,100 | 100 | 30 | 100개~ 30원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=CL10B224KA8NNNC) | [선택: 값·패키지 일치 후보] 25V X7R |
| 4A | 4 | C4, C7, C18 | 3 | `GRM188R61E106KA73D` muRata 10uF ±10% 25V Ceramic Capacitor X5R 0603 | LCSC | 578,210 | 10 | 110 | 10개~ 110원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=GRM188R61E106KA73D) | [선택: 값·패키지 일치 후보] 25V X5R(Murata). 재질 확인 필요 |
| 5A | 5 | C10 | 1 | `CL10C330JB8NNNC` Samsung Electro-Mechanics CAP CER 33PF 50V C0G/NP0 0603 | Digi-Key | 1,426,874 | 1 | 160 | 1개~ 160원 / 4,000개~ 30원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=CL10C330JB8NNNC) | [선택: 값·패키지 일치 후보] 50V C0G ±5%. BOM의 25V보다 높은 내압 |
| 5B | 5 | C10 | 1 | `CL10C330JB8NNNC` Samsung Electro-Mechanics 33pF ±5% 50V Ceramic Capacitor C0G 0603 | LCSC | 22,900 | 50 | 30 | 50개~ 30원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=CL10C330JB8NNNC) | [선택: 값·패키지 일치 후보] 50V C0G ±5%. BOM의 25V보다 높은 내압 |
| 6 | 6 | C12 | 1 | `15uF/16V` (C0805) | — | 확인 필요 | 확인 필요 | **확인 필요** | — | 후보 형번 `CL21A156KOCLRNC`, `CL21A156KOQNNNE`, `CL21A156`로 검색했으나 15µF 16V 0805 행을 읽지 못함 | **가격 없음. 합계에서 빠짐.** 내압·재질도 확인 필요(4.3절 #4) |
| 7A | 7 | C15 | 1 | `CL10B103KB8NNNC` Samsung Electro-Mechanics CAP CER 10000PF 50V X7R 0603 | Digi-Key | 24,446 | 1 | 160 | 1개~ 160원 / 4,000개~ 20원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=CL10B103KB8NNNC) | [선택: 값·패키지 일치 후보] 50V X7R |
| 7B | 7 | C15 | 1 | `CL10B103KB8NNNC` Samsung Electro-Mechanics 10nF ±10% 50V Ceramic Capacitor X7R 0603 | LCSC | 788,000 | 50 | 30 | 50개~ 30원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=CL10B103KB8NNNC) | [선택: 값·패키지 일치 후보] 50V X7R |
| 8A | 8 | C17 | 1 | `CL21A226MAQNNNE` Samsung Electro-Mechanics 22uF ±20% 25V Ceramic Capacitor X5R 0805 | LCSC | 204,320 | 20 | 110 | 20개~ 110원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=CL21A226MAQNNNE) | [선택: 값·패키지 일치 후보] 25V X5R. C17의 내압·재질은 확인 필요(4.3절 #4) |
| 9A | 9 | C20, C22, C24 | 3 | `CL21B104KBCNNNC` Samsung Electro-Mechanics 100nF ±10% 50V Ceramic Capacitor X7R 0805 | LCSC | 720 | 20 | 30 | 20개~ 30원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=CL21B104KBCNNNC) | [선택: 값·패키지 일치 후보] 50V X7R |
| 10A | 10 | C21, C23, C25 | 3 | `RVT1E221M0607` Honor Elec 220uF ±20% 25V Aluminum Electrolytic Capacitors | LCSC | 83,710 | 10 | 130 | 10개~ 130원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=RVT1E221M0607) | LCSC에 같은 형번 2행(ROQANG, Honor Elec). 선택은 계산 규칙에 따름 |
| 10B | 10 | C21, C23, C25 | 3 | `RVT1E221M0607` ROQANG 220uF ±20% 25V Aluminum Electrolytic Capacitors 2000hrs@105℃ | LCSC | 568,820 | 20 | 110 | 20개~ 110원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=RVT1E221M0607) | LCSC에 같은 형번 2행(ROQANG, Honor Elec). 선택은 계산 규칙에 따름 |
| 11A | 11 | CN1 | 1 | `ZX-XH2.54-2PWZ` Megastar Connector Header 2 position 2.5mm Pitch 3A Right Angle -25℃~+ | LCSC | 166,450 | 50 | 50 | 50개~ 50원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=ZX-XH2.54-2PWZ) | 형번 일치 |
| 12A | 12 | CN2 | 1 | `B2B-PH-SM4-TB(LF)(SN)` JST Connector Header 2 position 2mm Pitch 2A Surface Mount,Vertical -2 | LCSC | 110,595 | 5 | 390 | 5개~ 390원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=B2B-PH-SM4-TB) | 형번 일치(LCSC·Mouser·Element14 모두 같은 형번) |
| 13A | 13 | D1, D2, D5 | 3 | `SMBJ9.0A-E3/5B` VISHAY 15.4VC Clamp 39A@10/1000us Ipp TVS DIODE SMB(DO-214AA) | LCSC | 3,030 | 5 | 290 | 5개~ 290원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=SMBJ9.0A) | 형번 일치(Vishay) |
| 14 | 14 | D3, D4 | 2 | `LED/R` (D_SOD_523, 적외선 LED로 추정되나 형번 없음) | — | — | — | **미확인** | — | — | **형번이 없어 검색하지 않음. 합계에서 빠짐**(4.3절 #3) |
| 15A | 15 | DC1 | 1 | `KH-DC-007B-2.1G` kinghelm Power Barrel Connector Jack Through Hole, Right Angle | LCSC | 1,145 | 1 | 1,090 | 1개~ 1,090원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=KH-DC-007B-2.1G) | 형번 일치 |
| 16A | 16 | F1, F2, F3 | 3 | `SMD2920P300TF/15` RUILON 15V 3A 40A 6A 12mΩ 2920 PTC Resettable Fuses RoHS | LCSC | 2,960 | 5 | 440 | 5개~ 440원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=SMD2920P300TF/15) | 형번 일치. 제조사는 페이지 표기(RUILON) |
| 17A | 17 | H1 | 1 | `PZ254V-11-06P` XFCN Pin Header 6 Position 2.54mm Pitch Single Row Through Hole -40℃~+ | LCSC | 88,500 | 20 | 100 | 20개~ 100원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=PZ254V-11-06P) | 형번 일치 |
| 18A | 18 | H2 | 1 | `PZ254V-11-10P` XFCN Pin Header 10 Position 2.54mm Pitch Single Row Through Hole -40℃~ | LCSC | 34,160 | 10 | 140 | 10개~ 140원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=PZ254V-11-10P) | 형번 일치 |
| 19A | 19 | H3, H4 | 2 | `PZ254V-11-08P` XFCN Pin Header 8 Position 2.54mm Pitch Single Row Through Hole -40℃~+ | LCSC | 261,300 | 10 | 120 | 10개~ 120원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=PZ254V-11-08P) | 형번 일치 |
| 20A | 20 | L1 | 1 | `PIO75-2R7MT` FH 5A 2.7uH ±20% 23mΩ Unshielded Inductor SMD,7.8x7mm Fixed Inductors  | LCSC | 675 | 5 | 180 | 5개~ 180원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=PIO75-2R7MT) | 형번 일치 |
| 21A | 21 | P1, P2, P3 | 3 | `292253-3` TE Connectivity Connector Header 3 position 2mm Pitch Right Angle | LCSC | 390 | 5 | 180 | 5개~ 180원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=292253-3) | 형번 일치 |
| 22A | 22 | Q1 | 1 | `AOSP36326C` AOS N-Channel 30V 12A 2.5W Surface Mount SOIC-8 | LCSC | 32,340 | 5 | 330 | 5개~ 330원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=AOSP36326C) | 형번 일치 |
| 23A | 23 | Q2 | 1 | `BC807` ALJ Bipolar (BJT) Transistor PNP 45V 0.5A 100MHz 0.3W Surface Mount SO | LCSC | 65,350 | 50 | 40 | 50개~ 40원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=BC807) | 형번 `BC807`만으로 일치(그룹 접미사 -16/-25/-40 없음). hFE 등급은 확인 필요 |
| 24A | 24 | Q3 | 1 | `AMS1117-3.3` GOODWORK Linear Voltage Regulator IC Positive Fixed 1 Output 1A SOT-89 | LCSC | 90,770 | 10 | 110 | 10개~ 110원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=AMS1117-3.3) | [선택: 형번·패키지(SOT-89) 일치, 제조사 GOODWORK]. 핀 배치 일치 여부는 확인 필요 |
| 25A | 25 | R1, R6, R7, R11, R12, R13 | 6 | `RC0603FR-0710KL` YAGEO 100mW 10kΩ 75V Thick Film Resistor ±100ppm/℃ ±1% 0603 Chip Resis | LCSC | 5,723,400 | 100 | 10 | 100개~ 10원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=RC0603FR-0710KL) | [선택: 값·패키지·허용오차 일치 후보] 1% 0603 |
| 26A | 26 | R2, R3, R4 | 3 | `RC0603FR-074K7L` YAGEO 100mW 4.7kΩ 75V Thick Film Resistor ±100ppm/℃ ±1% 0603 Chip Resi | LCSC | 6,909,500 | 100 | 10 | 100개~ 10원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=RC0603FR-074K7L) | [선택: 값·패키지·허용오차 일치 후보] 1% 0603 |
| 27A | 27 | R5 | 1 | `RC0603FR-0710RL` YAGEO RES 10 OHM 1% 1/10W 0603 | Digi-Key | 15,458 | 1 | 160 | 1개~ 160원 / 5,000개~ 20원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=RC0603FR-0710RL) | [선택: 값·패키지·허용오차 일치 후보] 1% 0603 |
| 27B | 27 | R5 | 1 | `RC0603FR-0710RL` YAGEO 100mW 10Ω 75V Thick Film Resistor ±1% ±200ppm/℃ 0603 Chip Resist | LCSC | 9,634,500 | 100 | 20 | 100개~ 20원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=RC0603FR-0710RL) | [선택: 값·패키지·허용오차 일치 후보] 1% 0603 |
| 28A | 28 | R8 | 1 | `RC0603FR-07220KL` YAGEO RES 220K OHM 1% 1/10W 0603 | Digi-Key | 241,030 | 1 | 160 | 1개~ 160원 / 5,000개~ 10원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=RC0603FR-07220KL) | [선택: 값·패키지·허용오차 일치 후보] 1% 0603. R8 값은 4.3절 #2 확인 필요 |
| 28B | 28 | R8 | 1 | `RC0603FR-07220KL` YAGEO 220kΩ 100mW 75V Thick Film Resistor ±100ppm/℃ ±1% 0603 Chip Resi | LCSC | 626,200 | 100 | 10 | 100개~ 10원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=RC0603FR-07220KL) | [선택: 값·패키지·허용오차 일치 후보] 1% 0603. R8 값은 4.3절 #2 확인 필요 |
| 29A | 29 | R9 | 1 | `RC0603FR-0730KL` YAGEO 후막 저항기 - SMD General Purpose Chip Resistor 0603, 30kOhms, 1%, 1/ | Mouser | 353,819 | 1 | 160 | 1개~ 160원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=RC0603FR-0730KL) | [선택: 값·패키지·허용오차 일치 후보] 1% 0603. R9 값은 4.3절 #2 확인 필요 |
| 29B | 29 | R9 | 1 | `RC0603FR-0730KL` YAGEO 100mW 30kΩ 75V Thick Film Resistor ±100ppm/℃ ±1% 0603 Chip Resis | LCSC | 213,600 | 100 | 10 | 100개~ 10원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=RC0603FR-0730KL) | [선택: 값·패키지·허용오차 일치 후보] 1% 0603. R9 값은 4.3절 #2 확인 필요 |
| 30A | 30 | R10, R14 | 2 | `RC0603FR-0720KL` YAGEO 100mW 20kΩ 75V Thick Film Resistor ±100ppm/℃ ±1% 0603 Chip Resis | LCSC | 3,820,800 | 100 | 10 | 100개~ 10원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=RC0603FR-0720KL) | [선택: 값·패키지·허용오차 일치 후보] 1% 0603 |
| 31A | 31 | R15 | 1 | `RC1206FR-071KL` YAGEO RES 1K OHM 1% 1/4W 1206 | Digi-Key | 427,178 | 1 | 180 | 1개~ 180원 / 5,000개~ 30원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=RC1206FR-071KL) | [선택: 값·패키지 일치 후보] 1% 1206. R15 허용오차는 4.3절 #1 확인 필요 |
| 31B | 31 | R15 | 1 | `RC1206FR-071KL` YAGEO 1kΩ 250mW 200V Thick Film Resistor ±100ppm/℃ ±1% 1206 Chip Resis | LCSC | 2,558,200 | 100 | 30 | 100개~ 30원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=RC1206FR-071KL) | [선택: 값·패키지 일치 후보] 1% 1206. R15 허용오차는 4.3절 #1 확인 필요 |
| 32A | 32 | R16 | 1 | `RC0603FR-07100KL` YAGEO 100mW 100kΩ 75V Thick Film Resistor ±100ppm/℃ ±1% 0603 Chip Resi | LCSC | 8,153,000 | 100 | 10 | 100개~ 10원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=RC0603FR-07100KL) | [선택: 값·패키지·허용오차 일치 후보] 1% 0603 |
| 33A | 33 | R17 | 1 | `RC0603FR-0722KL` YAGEO RES 22K OHM 1% 1/10W 0603 | Digi-Key | 217,039 | 1 | 160 | 1개~ 160원 / 5,000개~ 10원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=RC0603FR-0722KL) | [선택: 값·패키지·허용오차 일치 후보] 1% 0603 |
| 34A | 34 | SN1 | 1 | `SN74LVC1G126DBVR` TEXAS INSTRUMENTS TEXAS INSTRUMENTS - SN74LVC1G126DBVR - Buffer / Line | Element14 | 8,982 | 5 | 220 | 5개~ 220원 / 500개~ 100원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=SN74LVC1G126) | [선택: 패키지 SOT-23-5 일치 후보 `…DBVR`] BOM에는 접미사 없음 |
| 35A | 35 | SN2 | 1 | `SN74LVC1G125DBVR` TI 1.65V~5.5V 1 1 3.7ns@3.3V,15pF SOT-23-5 Buffers, Drivers, Receivers | LCSC | 48,345 | 5 | 190 | 5개~ 190원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=SN74LVC1G125) | [선택: 패키지 SOT-23-5 일치 후보 `…DBVR`] BOM에는 접미사 없음 |
| 36A | 36 | SW1 | 1 | `SS-12D06L5` XKB Connection Slide Switch SPDT 3A @ 250V Through Hole Rectangular Co | LCSC | 1,920 | 1 | 780 | 1개~ 780원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=SS-12D06L5) | 형번 일치 |
| 37A | 37 | U1 | 1 | `QMI8658A` QST LGA-14 Accelerometers | LCSC | 7,890 | 1 | 3,670 | 1개~ 3,670원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=QMI8658A) | 형번 일치 |
| 38A | 38 | U2 | 1 | `LM74502DDFR` TI 3.2V~65V Active High 1 High Side Switch TSOT-23-8 OR Controllers, I | LCSC | 8,289 | 1 | 1,970 | 1개~ 1,970원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=LM74502DDFR) | 형번 일치(페이지 표기 TSOT-23-8) |
| 39A | 39 | U3 | 1 | `TPS566238RQFR` TI Buck Switching Regulator IC Adjustable 0.6V~7V 1 Output 6A VQFN-9-H | LCSC | 205 | 1 | 1,710 | 1개~ 1,710원 | [검색](https://www.devicemart.co.kr/goods/search?search_text=TPS566238RQFR) | 형번 일치(BOM 풋프린트 이름의 `PRQFR`와 표기 차이는 4.3절 #6) |

- **수량 구간:** 페이지는 행마다 **한 개의 최소구매 수량과 그때의 단가**만 보여 줍니다(Digi-Key·Element14는 릴 수량 행이 따로 있는 경우만 구간이 보임). 중간 구간의 할인은 확인 필요이므로, 4절은 **선택한 행의 표시 단가를 구매 수량 전체에 그대로** 곱했습니다. 실제 구간 할인이 있으면 부품비는 더 낮을 수 있습니다.
- **주문 배수(order multiple):** 페이지에 표시되지 않았습니다. 최소구매 수량 이상이면 1개 단위로 살 수 있다고 계산했습니다. 이 가정은 페이지에서 확인하지 못했으므로 **확인 필요**입니다.
- 디바이스마트 패널에는 제조사 부품 번호의 대체품(예: 같은 값의 다른 제조사)이 함께 표시됩니다. 이 표는 형번이 BOM과 같거나, 위 비고에 적은 후보 형번만 썼습니다.
- 재고가 계산에 필요한 구매 수량(30장 기준 포함)보다 적은 행은 그 수량의 선택에서 제외했습니다.

## 4. 부품비: 5장, 10장, 30장

### 4.1 계산 규칙

- 필요 개수 = 장당 수량 × 장 수 N.
- 구매 개수 = max(필요 개수, 최소구매). 주문 배수는 확인하지 못해 1로 봄(3절).
- 줄 비용 = 구매 개수 × 선택 행의 단가. 남는 부품값 = (구매 개수 − 필요 개수) × 단가.
- 선택 행: 3절의 행 중, 재고가 구매 개수 이상이면서 **줄 비용이 가장 낮은 행**을 N마다 골랐습니다. LCSC·Mouser·Digi-Key·Element14 패널의 행만 후보로 썼고, 디바이스마트 패널에 함께 표시되는 중개상(UNIKEYIC) 행은 쓰지 않았습니다.
- 합계는 **가격을 읽은 37줄만** 더했습니다. 6번(C12)과 14번(D3·D4)은 **합계에서 빠졌습니다.**

### 4.2 줄별 계산

각 칸은 `선택 행 / 구매 개수 / 줄 비용(원) / 남는 값(원)`입니다.

| 줄 | 지정자 | 장당 | 5장 (필요 장당×5) | 10장 | 30장 |
| --- | --- | ---: | --- | --- | --- |
| 1 | C1, C14 | 2 | 1A / 10 / 400 / 0 | 1A / 20 / 800 / 0 | 1A / 60 / 2,400 / 0 |
| 2 | C2, C5, C6, C8, C9, C11, C13, C16, C19 | 9 | 2A / 100 / 2,000 / 1,100 | 2A / 100 / 2,000 / 200 | 2A / 270 / 5,400 / 0 |
| 3 | C3 | 1 | 3A / 5 / 800 / 0 | 3A / 10 / 1,600 / 0 | 3B / 100 / 3,000 / 2,100 |
| 4 | C4, C7, C18 | 3 | 4A / 15 / 1,650 / 0 | 4A / 30 / 3,300 / 0 | 4A / 90 / 9,900 / 0 |
| 5 | C10 | 1 | 5A / 5 / 800 / 0 | 5B / 50 / 1,500 / 1,200 | 5B / 50 / 1,500 / 600 |
| 6 | C12 | 1 | **확인 필요**, 합계에서 빠짐 | **확인 필요**, 합계에서 빠짐 | **확인 필요**, 합계에서 빠짐 |
| 7 | C15 | 1 | 7A / 5 / 800 / 0 | 7B / 50 / 1,500 / 1,200 | 7B / 50 / 1,500 / 600 |
| 8 | C17 | 1 | 8A / 20 / 2,200 / 1,650 | 8A / 20 / 2,200 / 1,100 | 8A / 30 / 3,300 / 0 |
| 9 | C20, C22, C24 | 3 | 9A / 20 / 600 / 150 | 9A / 30 / 900 / 0 | 9A / 90 / 2,700 / 0 |
| 10 | C21, C23, C25 | 3 | 10A / 15 / 1,950 / 0 | 10B / 30 / 3,300 / 0 | 10B / 90 / 9,900 / 0 |
| 11 | CN1 | 1 | 11A / 50 / 2,500 / 2,250 | 11A / 50 / 2,500 / 2,000 | 11A / 50 / 2,500 / 1,000 |
| 12 | CN2 | 1 | 12A / 5 / 1,950 / 0 | 12A / 10 / 3,900 / 0 | 12A / 30 / 11,700 / 0 |
| 13 | D1, D2, D5 | 3 | 13A / 15 / 4,350 / 0 | 13A / 30 / 8,700 / 0 | 13A / 90 / 26,100 / 0 |
| 14 | D3, D4 | 2 | **미확인**, 합계에서 빠짐 | **미확인**, 합계에서 빠짐 | **미확인**, 합계에서 빠짐 |
| 15 | DC1 | 1 | 15A / 5 / 5,450 / 0 | 15A / 10 / 10,900 / 0 | 15A / 30 / 32,700 / 0 |
| 16 | F1, F2, F3 | 3 | 16A / 15 / 6,600 / 0 | 16A / 30 / 13,200 / 0 | 16A / 90 / 39,600 / 0 |
| 17 | H1 | 1 | 17A / 20 / 2,000 / 1,500 | 17A / 20 / 2,000 / 1,000 | 17A / 30 / 3,000 / 0 |
| 18 | H2 | 1 | 18A / 10 / 1,400 / 700 | 18A / 10 / 1,400 / 0 | 18A / 30 / 4,200 / 0 |
| 19 | H3, H4 | 2 | 19A / 10 / 1,200 / 0 | 19A / 20 / 2,400 / 0 | 19A / 60 / 7,200 / 0 |
| 20 | L1 | 1 | 20A / 5 / 900 / 0 | 20A / 10 / 1,800 / 0 | 20A / 30 / 5,400 / 0 |
| 21 | P1, P2, P3 | 3 | 21A / 15 / 2,700 / 0 | 21A / 30 / 5,400 / 0 | 21A / 90 / 16,200 / 0 |
| 22 | Q1 | 1 | 22A / 5 / 1,650 / 0 | 22A / 10 / 3,300 / 0 | 22A / 30 / 9,900 / 0 |
| 23 | Q2 | 1 | 23A / 50 / 2,000 / 1,800 | 23A / 50 / 2,000 / 1,600 | 23A / 50 / 2,000 / 800 |
| 24 | Q3 | 1 | 24A / 10 / 1,100 / 550 | 24A / 10 / 1,100 / 0 | 24A / 30 / 3,300 / 0 |
| 25 | R1, R6, R7, R11, R12, R13 | 6 | 25A / 100 / 1,000 / 700 | 25A / 100 / 1,000 / 400 | 25A / 180 / 1,800 / 0 |
| 26 | R2, R3, R4 | 3 | 26A / 100 / 1,000 / 850 | 26A / 100 / 1,000 / 700 | 26A / 100 / 1,000 / 100 |
| 27 | R5 | 1 | 27A / 5 / 800 / 0 | 27A / 10 / 1,600 / 0 | 27B / 100 / 2,000 / 1,400 |
| 28 | R8 | 1 | 28A / 5 / 800 / 0 | 28B / 100 / 1,000 / 900 | 28B / 100 / 1,000 / 700 |
| 29 | R9 | 1 | 29A / 5 / 800 / 0 | 29B / 100 / 1,000 / 900 | 29B / 100 / 1,000 / 700 |
| 30 | R10, R14 | 2 | 30A / 100 / 1,000 / 900 | 30A / 100 / 1,000 / 800 | 30A / 100 / 1,000 / 400 |
| 31 | R15 | 1 | 31A / 5 / 900 / 0 | 31A / 10 / 1,800 / 0 | 31B / 100 / 3,000 / 2,100 |
| 32 | R16 | 1 | 32A / 100 / 1,000 / 950 | 32A / 100 / 1,000 / 900 | 32A / 100 / 1,000 / 700 |
| 33 | R17 | 1 | 33A / 5 / 800 / 0 | 33A / 10 / 1,600 / 0 | 33A / 30 / 4,800 / 0 |
| 34 | SN1 | 1 | 34A / 5 / 1,100 / 0 | 34A / 10 / 2,200 / 0 | 34A / 30 / 6,600 / 0 |
| 35 | SN2 | 1 | 35A / 5 / 950 / 0 | 35A / 10 / 1,900 / 0 | 35A / 30 / 5,700 / 0 |
| 36 | SW1 | 1 | 36A / 5 / 3,900 / 0 | 36A / 10 / 7,800 / 0 | 36A / 30 / 23,400 / 0 |
| 37 | U1 | 1 | 37A / 5 / 18,350 / 0 | 37A / 10 / 36,700 / 0 | 37A / 30 / 110,100 / 0 |
| 38 | U2 | 1 | 38A / 5 / 9,850 / 0 | 38A / 10 / 19,700 / 0 | 38A / 30 / 59,100 / 0 |
| 39 | U3 | 1 | 39A / 5 / 8,550 / 0 | 39A / 10 / 17,100 / 0 | 39A / 30 / 51,300 / 0 |

### 4.3 합계

| 장 수 N | 줄 비용 합계(원) | 그중 남는 부품값(원) | 필요분 값(원) | 장당 부품비(원) = 합계 ÷ N | Luwu 33,465원 대비 |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 5 | 95,800 | 13,100 | 82,700 | 19,160 | 57.3% |
| 10 | 172,100 | 12,900 | 159,200 | 17,210 | 51.4% |
| 30 | 476,200 | 11,200 | 465,000 | 15,873 | 47.4% |

**이 합계는 확인한 37줄(부품 67개)만의 값이므로 "최소값"입니다.** 가격을 읽지 못한 C12(15µF/16V, 0805, 1개), 형번이 없는 D3·D4(`LED/R`, 2개)가 빠져 있습니다. 장당 부품비를 N으로 나눈 값은 반올림했습니다.

## 5. 확인하지 못한 항목 요약

| 항목 | 상태 |
| --- | --- |
| C12 15µF/16V 0805 (1개) | 확인 필요. 후보 형번 3개로 검색해 일치 행을 읽지 못함. 합계에서 빠짐 |
| D3, D4 `LED/R` SOD-523 (2개) | **미확인**(형번 없음, 4.3절 #3). 합계에서 빠짐 |
| 수량 구간 할인, 주문 배수, 부가세 포함 여부, 부품 배송비 | 확인 필요 |
| 0603 커패시터 중 1µF·10µF는 X5R 후보 | BOM의 "25V" 외 재질 정보가 없어 일치 여부 확인 필요(4.3절 #5) |
| C17 22µF 0805 | 후보는 25V X5R. BOM에 내압이 없어 확인 필요 |
| R15 1kΩ 1206 허용오차 | BOM은 ±1%, 설명은 ±5%(4.3절 #1). 후보는 ±1% |
| Q3 AMS1117-3.3V SOT-89 | 후보는 GOODWORK SOT-89 행. 제조사·핀 배치 확인 필요 |
| SN1, SN2 | 후보는 `…DBVR`(SOT-23-5). BOM에 접미사 없음 |
| Digi-Key·Mouser·LCSC 사이트의 원래 가격 | 봇 확인 때문에 열지 못함 |
| PCB 제작비, 조립 접합부당 요금, 배송비, 관세 | [6절](#6-pcb-제작비조립비셋업비배송비) |

## 6. PCB 제작비, 조립비, 셋업비, 배송비

공개 페이지에서 읽은 값만 적었습니다. 견적 계산기는 파일 업로드나 로그인이 필요하므로 쓰지 않았습니다. 이 보드의 조건: 4층, 약 68.6 × 53.3 mm, 양면 실장, 관통홀(THT) 부품 있음([PCBA_ORDER_V1.1.md](PCBA_ORDER_V1.1.md) 2절).

| 항목 | 값 | 원화(1 USD = 1,338.60) | 출처 | 비고 |
| --- | --- | ---: | --- | --- |
| PCB 제작비 (4층, 68.6×53.3 mm) | **확인 필요** | — | — | 공개 페이지에서 이 사양의 가격을 읽지 못함. PCBWay 안내 문구의 "1-14 layers PCB Fab $5 /10pcs"는 시작가 문구이며 이 사양의 가격이 아님 [웹 2026-12-29] ([PCBWay](https://www.pcbway.com/pcb-assembly.html)). 계산에 쓰지 않음 |
| JLCPCB Economic 셋업비 | $8.18 | 10,950원 | [JLCPCB 요금 페이지](https://jlcpcb.com/help/article/pcb-assembly-price) [웹 2026-12-29] | Economic이 양면 실장·이 보드를 받는지는 확인 필요 |
| JLCPCB Economic 스텐실 | $1.53 | 2,048원 | 같은 페이지 | 같은 조건 |
| JLCPCB Standard 셋업비 (양면) | $51.12 | 68,429원 | 같은 페이지 (단면 $25.56) | |
| JLCPCB Standard 스텐실 (양면 실장) | $16.42 | 21,980원 | 같은 페이지 (단면 $8.21) | |
| JLCPCB 접합부당 요금 | Economic SMT 접합부당 $0.0016(1~100,000개), 수작업 접합부당 $0.0164(1~10,000개) 등 | **확인 필요** | 같은 페이지 | 이 보드의 접합부 개수를 확정하지 못해 총액을 계산하지 않음. 계산에 쓰지 않음 |
| JLCPCB 수작업 인건비 | 주문당 $3.58 | 4,792원 | 같은 페이지 | 관통홀 부품에 적용되는지 확인 필요. 계산에 쓰지 않음 |
| JLCPCB 부품 관련 추가 요금 | 요금표에 "Feeder Loading $3.07", "Extend $1.53 Basic/Extend"(Economic·Standard 열의 배치와 적용 단위는 페이지 표기상 불명확)로 적혀 있음 | **확인 필요** | 같은 페이지 | 부품 종류 수가 확정되지 않았고 해석이 불확실해 계산에 쓰지 않음 |
| JLCPCB X-ray 검사 | QFN 등 무연 패키지에 필요, 부품 개수 구간별 요금 | **확인 필요** | 같은 페이지 | 대상 개수 확인 필요 |
| JLCPCB 조립 최소 수량 | 2장부터 ("Start from just 2 boards") | — | [JLCPCB PCB Assembly](https://jlcpcb.com/pcb-assembly) [웹 2026-12-29] | 같은 페이지는 SMT·THT 혼합 조립과 양면 조립을 지원한다고 안내함 |
| JLCPCB 조립 시작가 문구 | "PCBA pricing starts at $8 setup + $0.0016 per solder joint" | — | 같은 페이지 | 시작가 문구. 이 보드의 가격이 아님 |
| PCBWay 조립 시작가 문구 | "PCBA ... $29 /20 pcs", "provides free stencil" | **확인 필요** | [PCBWay](https://www.pcbway.com/pcb-assembly.html) [웹 2026-12-29] | 시작가 문구이며 조건이 적혀 있지 않아 계산에 쓰지 않음. 같은 페이지의 "$15 /pcs" 항목이 무엇의 값인지도 확인 필요 |
| 배송비 (PCB·부품·완제품) | **확인 필요** | — | — | 결제 단계에서만 표시됨. Luwu 25 USD도 배송비·관세·부가세 별도 |
| 관세·부가세 | **확인 필요** | — | — | |

**고정비 F로 쓴 값** (한 번 주문할 때 장 수와 무관한 값. 공개 페이지에서 읽은 것만):

- 시나리오 A (Economic): 셋업비 10,950원 + 스텐실 2,048원 = **12,998원**
- 시나리오 B (Standard, 양면): 셋업비 68,429원 + 스텐실 21,980원 = **90,409원**
- 두 시나리오 모두 배송비, 관세·부가세, 부품 배송비, 접합부당 요금, 수작업 인건비, PCB 제작비가 **빠져 있으므로 최소값**입니다. 이 보드가 Economic 조립 조건을 충족하는지 확인하지 못했으므로 A는 가장 낮은 가능성입니다.

## 7. 손익분기 수량

식: **손익분기 수량 N = 고정비 F ÷ (33,465원 − 장당 비용 c)**. 장당 비용 c는 최소 구매 수량 때문에 남는 부품값을 포함한 장당 부품비입니다(4.3절). c가 N에 따라 달라지므로 N별로 계산했습니다.

c에는 **PCB 제작비, 조립 접합부당 요금, 배송비가 들어 있지 않으므로 "최소값"**이고, 따라서 아래 N은 모두 **"하한"**입니다(미확인 비용이 더해질수록 c가 커져 N도 커집니다).

| N | c(최소값) = 장당 부품비 | 33,465 − c | F 시나리오 A로 N 하한 | F 시나리오 B로 N 하한 |
| ---: | ---: | ---: | ---: | ---: |
| 5 | 19,160원 | 14,305원 | 0.91장 이상 → **1장 이상** | 6.32장 이상 → **7장 이상** |
| 10 | 17,210원 | 16,255원 | 0.80장 이상 → **1장 이상** | 5.56장 이상 → **6장 이상** |
| 30 | 15,873원 | 17,592원 | 0.74장 이상 → **1장 이상** | 5.14장 이상 → **6장 이상** |

해석:
- 시나리오 A의 하한은 1장 안팎으로 사실상 의미가 없습니다. 읽지 못한 PCB 제작비와 조립비가 장당 14,305원(5장)~17,592원(30장)(위 표의 `33,465 − c`)를 넘으면 직접 제작이 Luwu보다 싸지지 않기 때문입니다.
- 시나리오 B의 하한은 N=5에서 약 6.3장으로 5장보다 큽니다. 즉 **5장을 만들면 확인된 비용만으로도 이미 Luwu 구매보다 비쌉니다**(고정비 90,409원 ÷ 5 = 18,082원 + 장당 부품비 19,160원 = 37,242원 > 33,465원, [8절](#8-검산)). 10장과 30장의 하한은 각각 약 5.6장, 5.1장으로, 읽지 못한 비용이 0원일 때만 성립하는 값입니다.
- 장당 비용이 33,465원 이상이 되는 경우만 "직접 제작이 더 싸지지 않음"으로 결론낼 수 있습니다. 시나리오 B의 5장은 이 조건을 이미 넘지만, 이 보드가 Standard 조립으로 접수되는지는 확인 필요이므로 확정하지 않았습니다.
- **확정 결론: 판정 불가(확인 필요).** 확인된 비용만으로는 장당 비용이 33,465원 미만인 경우(시나리오 A, 또는 B의 10·30장)가 남아 있고, 가장 큰 비용인 PCB 제작비·접합부당 요금·배송비를 읽지 못했습니다.
- Luwu 가격(25 USD)에는 배송비·관세·부가세가 들어 있지 않아 이 비교에서도 같은 조건으로 뺐습니다(확인 필요). 직접 제작의 시간, 불량 위험, 라이선스(CC BY-NC-SA 4.0, 비상업) 비용은 비교에 넣지 않았습니다.

| N | 장당 확인 비용 (A) = (F_A + 부품 합계) ÷ N | 장당 확인 비용 (B) = (F_B + 부품 합계) ÷ N | Luwu |
| ---: | ---: | ---: | ---: |
| 5 | 21,760원 (최소값) | 37,242원 (최소값) | 33,465원 |
| 10 | 18,510원 (최소값) | 26,251원 (최소값) | 33,465원 |
| 30 | 16,307원 (최소값) | 18,887원 (최소값) | 33,465원 |

이 표의 값에는 PCB 제작비, 접합부당 요금, 배송비가 없습니다. 모두 "최소값"입니다.

## 8. 검산

아래 값은 이 문서 표의 숫자만으로 `python3 -I -c`로 다시 계산해 일치함을 확인했습니다.

**환율과 Luwu 가격:** 25.00 × 1,338.60 = 33,465.00 → 33,465원.

**JLCPCB 환산:** 8.18 × 1,338.60 = 10,949.7 → 10,950원, 1.53 × 1,338.60 = 2,048.1 → 2,048원, 51.12 × 1,338.60 = 68,429.2 → 68,429원, 16.42 × 1,338.60 = 21,979.8 → 21,980원, 3.58 × 1,338.60 = 4,792.2 → 4,792원.

**고정비:** F_A = 10,950 + 2,048 = 12,998원. F_B = 68,429 + 21,980 = 90,409원.

**BOM 확인:** 39줄, 장당 수량 합 70개. 가격을 읽은 줄 37줄(67개) + 확인 필요 1줄(C12, 1개) + 미확인 1줄(D3·D4, 2개) = 39줄(70개).

**부품비 합계** (4.2절의 줄 비용 37개를 더함):

| N | 줄 비용 합계 | 남는 값 합계 | 필요분 = 합계 − 남는 값 | 장당 = 합계 ÷ N | 33,465 − 장당 | A: F_A ÷ 그 값 | B: F_B ÷ 그 값 |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 5 | 95,800 | 13,100 | 82,700 | 19,160.0 | 14,305.0 | 0.909 | 6.320 |
| 10 | 172,100 | 12,900 | 159,200 | 17,210.0 | 16,255.0 | 0.800 | 5.562 |
| 30 | 476,200 | 11,200 | 465,000 | 15,873.3 | 17,591.7 | 0.739 | 5.139 |

- N=5: (12,998 + 95,800) ÷ 5 = 21,759.6원 (A), (90,409 + 95,800) ÷ 5 = 37,241.8원 (B)
- N=10: (12,998 + 172,100) ÷ 10 = 18,509.8원 (A), (90,409 + 172,100) ÷ 10 = 26,250.9원 (B)
- N=30: (12,998 + 476,200) ÷ 30 = 16,306.6원 (A), (90,409 + 476,200) ÷ 30 = 18,887.0원 (B)

## 9. 남은 일

- PCB 제작비(4층), 조립 접합부당 요금, 확장 부품 요금, 배송비·관세는 견적(파일 업로드·로그인 필요)으로만 확인할 수 있어 이슈 #18의 범위 밖입니다. 따로 이슈를 만들어 확인해야 합니다.
- D3·D4의 형번을 먼저 정해야 합니다(4.3절 #3). C12의 형번도 정해야 합니다.
- LCSC·Digi-Key·Mouser 사이트의 가격은 봇 확인 때문에 열지 못했습니다. 조립 업체가 실제로 쓰는 부품 가격은 이 문서의 디바이스마트 가격과 다를 수 있습니다.

## 10. 변경 기록

- 2026-12-29: 초안 작성 (이슈 #18). 공개 페이지에서 읽은 값만 적었고, 견적·업로드·로그인·주문·업체 문의는 하지 않았으며 봇 확인 화면은 우회하지 않았습니다. 기존 파일은 수정하지 않았습니다.
