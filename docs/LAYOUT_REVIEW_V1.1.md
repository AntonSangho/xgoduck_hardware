# 확장보드 V1.1 원본 레이아웃의 데이터시트 준수 검토

[프로젝트](../readme.md) · [파일 검증 문서](PCBA_VERIFY_V1.1.md) · [주문 준비 문서](PCBA_ORDER_V1.1.md) · [PCBA 폴더](../PCBA/README.md) · 이슈 #30

자체 레이아웃을 만들기 전에, 원본 V1.1 거버가 주요 칩의 제조사 권장 사항을 따르는지 규칙별로 대조한 결과입니다. **파일 수준의 검토이며, 보드를 만들거나 측정한 적은 없습니다.** 업체에 업로드·견적·주문·문의하지 않았고, 포럼에도 올리지 않았습니다. 원본 파일과 KiCad 프로젝트는 수정하지 않았습니다.

측정값(거리·배선 폭·비아 수·동박 면적·내층 GND 덮임)의 전체 목록은 [`layout_review_report.txt`](../PCBA/order/V1.1/layout_review_report.txt)에 있고, [`layout_review_v1_1.py`](../PCBA/order/V1.1/layout_review_v1_1.py)가 만듭니다([6절](#6-다시-실행하는-방법)). 이 스크립트는 [`verify_v1_1.py`](../PCBA/order/V1.1/verify_v1_1.py)의 거버·드릴·회로도 파서와 동박 연결 분석을 고치지 않고 불러 씁니다. 좌표는 모두 **거버 원점 기준 mm**이며 CPL 좌표와 같은 좌표계입니다. 아래 표의 수치는 모두 이 보고서에 있는 값입니다(보고서의 절 번호는 `[U3-02]`처럼 규칙 번호 앞부분과 같습니다).

> **근거 표시**
> - **[제조사 데이터시트]** 부품 제조사(또는 유통사 배포본) 데이터시트. 원문을 열어 쪽과 문구를 확인한 것
> - **[EVM 설명서]** 제조사 평가 모듈 사용자 설명서. 권장이 아니라 **한 가지 예**를 설명한 글
> - **[일반 관행]** 제조사 문서에 없는 일반 설계 관행. 제조사 권장이 아님
> - **[원본]** `PCBA/` 아래 공개 파일에서 직접 읽은 내용 / **[파생]** 스크립트로 계산한 값
> - **[추정]** 근거에서 이끌어 낸 추정 / **확인 필요** 확인하지 못한 것
>
> **판정 기준**
> - **준수 / 미준수:** 문서가 수치를 주었거나(값·폭·용량), 사실로 가를 수 있는 항목(같은 면, 부품 유무)만 판정합니다.
> - **판단 불가:** "가깝게", "넓게", "충분한"처럼 수치가 없는 권장입니다. **합격선을 임의로 만들지 않고 측정값만 적습니다.** 사람이 볼 항목은 [4절](#4-사람이-눈으로-확인할-항목)에 좌표와 함께 따로 모았습니다.
> - **해당 없음:** 이 회로에는 적용되지 않는 규칙입니다.

## 1. 요약

| 칩 | 규칙 수 | 준수 | 미준수 | 판단 불가 | 해당 없음 |
| --- | --- | --- | --- | --- | --- |
| U3 TPS566238 | 24 | 7 | 4 | 12 | 1 |
| U2 LM74502 + Q1 | 8 | 2 | 0 | 6 | 0 |
| U1 QMI8658A | 4 | 2 | 0 | 2 | 0 |
| Q3 AMS1117-3.3 | 4 | 0 | 0 | 3 | 1 |
| SN1 SN74LVC1G126 | 12 | 3 | 2 | 6 | 1 |
| SN2 SN74LVC1G125 | 12 | 4 | 1 | 6 | 1 |
| **합계** | **64** | **18** | **7** | **35** | **4** |

핵심만 적으면:

- **미준수 7건은 모두 수치나 사실로 가른 항목**입니다. U3 4건: 출력 커패시터 용량(공칭 22.1 µF, 권장 유효 44 µF 이상), 입력 커패시터 용량(공칭 15.1 µF, 권장 30 µF), IC 아래·VIN 둘레 비아 없음, BST 배선 폭(0.254 mm, 권장 15 mil = 0.381 mm). SN 3건: 신호선 폭(0.152 mm, 권장 8~12 mil) SN1·SN2, `TXEN` 90° 꺾임 1곳(SN1).
- **판단 불가가 가장 많습니다.** 문서에 수치가 없는 권장이 대부분이기 때문입니다. 그중 측정값이 눈에 띄는 것(출력 커패시터 PGND 비아가 7.9 mm 안에 없음, SW 동박 목 폭 0.420 mm 등)은 [3.2절](#32-판단-불가-중-측정값이-눈에-띄는-것-참고-판정-아님)에 따로 적었습니다.
- 층 구성은 **Top / G1(전원면: VCC5V·VDD3V3·BAT_IN) / G2(GND면) / Bottom**으로 읽혔습니다. 대상 칩 대부분이 Bottom에 있고 바로 옆 내층 G2는 칩 아래에서 GND 100 %에 가깝습니다. [원본][파생]

## 2. 칩별 규칙표

공통 설명:

- 인용은 문서 원문 그대로입니다(영어). `p.`는 PDF에 인쇄된 쪽 번호이며, 표시가 다르면 따로 적었습니다.
- "측정" 칸의 좌표는 패드 개구(솔더마스크 개구) 중심입니다. 동박 패드는 이보다 같거나 조금 작습니다. 층 이름은 Top(.GTL), G1, G2, Bottom(.GBL)입니다.
- "닿는 배선(선)"은 거버의 선 객체입니다. 대부분의 전원 연결은 선이 아니라 **동박 영역(면)** 으로 되어 있어 선 폭이 아니라 면적·단면 폭으로 적었습니다.
- 규칙 번호는 보고서의 절 번호와 같습니다(U3-02a → 보고서 `[U3-02]`).

### 2.1 U3 TPS566238RQFR (벅 레귤레이터, Bottom)

문서 **[S1]** TI TPS566231/TPS566238 데이터시트, 문서 번호 SLUSDQ7B (2020-05, 개정 2023-12), https://www.ti.com/lit/ds/symlink/tps566238.pdf · **[S2]** TI TPS566238EVM 사용자 설명서, SLUUC75B (2020-05, 개정 2021-06), https://www.ti.com/lit/ug/sluuc75b/sluuc75b.pdf. 모두 2026-12-31에 원문을 열어 확인.

U3 위치: CPL 중심 (31.943, 29.983), Bottom, 회전 180°. 핀 네트: 1 VCC(`N$C14.1`), 2 FB(`N$C10.2`), 3 EN(`N$R16.2`), 4 PGND(`GND`), 5·6 VIN(`BAT_IN`), 7 BST(`N$C8.1`), 8 SW(`N$C8.2`), 9 SS(`N$C15.1`). 패드 묶음 X 30.693~33.193, Y 28.895~30.896. 이 패키지(9핀 VQFN-HR)의 핀 배치도에는 노출 패드가 없습니다(S1 p.3 그림 4-1). [제조사 데이터시트]

| 규칙 | 출처 | 원문 인용 | 측정 (좌표·층·네트) | 판정 |
| --- | --- | --- | --- | --- |
| U3-01a | [제조사 데이터시트] S1 p.22 §7.4.1 | "Use a four-layer PCB for good thermal performance and with maximum ground plane. 55-mm × 60-mm, four-layer PCB with 2-1-1-2 oz copper is used as example." (앞 문장의 4층 부분) | 동박 거버 4개(.GTL .G1 .G2 .GBL). | **준수** |
| U3-01b | 위와 같음 ("maximum ground plane" 부분) | 위와 같음 | U3 패드 묶음 아래(5.00 mm²): G2 GND 100.0 %, G1은 GND 30.5 %(1.53 mm²)이고 나머지는 `VCC5V` 3.05 mm²(X 30.690~33.190, Y 28.900~30.120). 패드 묶음 + 3 mm 창(68.00 mm²): G2 GND 99.8 %, G1 GND 51.8 %(`VCC5V` 23.79 mm², `VDD3V3` 4.80 mm²). 수치 기준 없음 | **판단 불가** |
| U3-01c | [EVM 설명서] S2 p.7 §5.1 | "The bottom layer is a ground plane along with signal ground copper fill and the feed back trace from the point of regulation to the top of the resistor divider network. Two inner layers are ground plane." | EVM의 설명일 뿐 권장이 아님. V1.1의 G2는 GND면이지만 G1은 전원면(`VCC5V`·`VDD3V3`·`BAT_IN`)이라 EVM과 다름. Bottom U3 둘레(패드 묶음 + 6 mm, 203.00 mm²) GND 79.56 mm² / 전체 동박 175.66 mm² | **판단 불가** |
| U3-02a | [제조사 데이터시트] S1 p.22 §7.4.1 / [EVM 설명서] S2 p.7 | "Place the decoupling capacitors right across VIN and VCC as close as possible." / "The input decoupling capacitors, C1, C2, C3 and C4 are located as close to Vin pins and PGND pins of the IC as possible." | **같은 면(Bottom).** VIN 핀 U3.5(31.018, 29.396)·U3.6(31.018, 29.896) ↔ C13.1(29.312, 29.388) 가장자리 간격 **0.830 mm**, ↔ C12.2(27.229, 29.175) **2.738 mm**. PGND U3.4(32.193, 29.445) ↔ C13.2 2.174 mm, ↔ C12.1 4.085 mm. VCC U3.1(32.868, 30.396) ↔ C14.1(35.535, 30.480) **1.840 mm**, U3.4 ↔ C14.2 4.065 mm. U3.5·U3.6·C13.1·C12.2는 Bottom `BAT_IN` 동박 영역(면) 위 | **판단 불가** |
| U3-02b | [제조사 데이터시트] S1 p.3 Table 4-1 (VIN) | "Connect the input decoupling capacitors between VIN and PGND." | C12.2·C13.1 = `BAT_IN`, C12.1·C13.2 = `GND`. 회로도와 동박이 같음 | **준수** |
| U3-02c | [일반 관행] | (제조사 문구 아님) 입력 전류 고리(VIN 핀 → 입력 커패시터 → PGND 핀)는 작게 | 위 U3-02a의 간격(C13 0.830 / 2.174 mm, C12 2.738 / 4.085 mm). 고리 모양·면적은 [4절 H-01](#4-사람이-눈으로-확인할-항목) | **판단 불가** |
| U3-03a | [제조사 데이터시트] S1 p.22 §7.4.1 | "Place an output inductor and capacitors with IC at the same layer." | U3, L1, C16, C17 모두 Bottom | **준수** |
| U3-03b | 위와 같음 | "SW routing must be as short as possible to minimize EMI, and must be a width plane to carry big current." | U3.8(31.693, 30.195) ↔ L1.1(31.674, 36.568) 가장자리 간격 **3.821 mm**(중심 6.373 mm). 선(선) 없이 Bottom 동박 영역(면)으로 연결, SW 섬 면적 48.92 mm²(Bottom만). 두 패드를 잇는 직선의 단면 폭은 최소 **0.420 mm**(31.690, 31.095), 최대 9.280 mm. SW 섬에 비아 없음 | **판단 불가** |
| U3-04 | 위와 같음 | "Enough vias must be added to the PGND connection of the output capacitor and as close to the output pin as possible." | C17.1(29.667, 45.085)·C16.2(30.223, 47.168) GND 패드 둘레 GND 비아: **3 mm 안 0개**, 가장 가까운 GND 비아는 C17 **7.939 mm**·C16 **8.012 mm**, 둘 다 (38.360, 44.190). 두 패드는 Bottom GND 동박 영역(면) 위. U3.4 ↔ C17.1 간격 14.452 mm, ↔ C16.2 16.671 mm. 출력 쪽 `VCC5V`: L1.2(31.674, 41.968) ↔ C17.2 0.539 mm, ↔ C16.1 2.796 mm | **판단 불가** ("enough"에 수치 없음. [3.2절](#32-판단-불가-중-측정값이-눈에-띄는-것-참고-판정-아님) 참고) |
| U3-05a | 위와 같음 | "Place a BST resistor and capacitor with IC at the same layer, close to BST and SW plane." (같은 층 부분, 커패시터) | C8(BST–SW)과 U3 모두 Bottom | **준수** |
| U3-05b | 위와 같음 ("close to BST and SW plane" 부분) | 위와 같음 | U3.7(31.018, 30.396) ↔ C8.1(30.299, 33.172) **2.050 mm**, U3.8 ↔ C8.2(31.699, 33.172) **1.725 mm** | **판단 불가** |
| U3-05c | 위와 같음 | "TI recommends a 15-mil width trace to reduce line parasitic inductance." | 15 mil = 0.381 mm. BST 네트(`N$C8.1`) 선 4개 모두 Bottom **폭 0.254 mm**(10 mil), 중심선 길이 합 3.32 mm. 0.381 mm 이상인 선 0개 | **미준수** |
| U3-05d | 위와 같음 ("BST resistor") | 위와 같음 | 회로도에 BST 저항이 없음. 핀 표(S1 p.3)는 BST–SW 커패시터만 요구 | **해당 없음** |
| U3-06 | 위와 같음 | "Feedback must be routed away from the switching node, BST node, or other high frequency signal." | FB 네트(`N$C10.2`)는 **Bottom에만** 있음(선 13개, 폭 0.254 mm, 길이 합 8.20 mm, 비아 없음). 같은 층 최소 간격: SW 동박까지 **0.690 mm**, BST까지 **1.324 mm**. 다른 층에서 겹침 0.00 mm². U3.2(32.868, 29.896) ↔ R9.2 3.901 mm, ↔ R8.1 5.687 mm | **판단 불가** |
| U3-07 | 위와 같음 | "The VIN trace must be wide to reduce the trace impedance and provide enough current capability." | VIN(`BAT_IN`)은 선이 아니라 Bottom 동박 영역(면). C13.1 → U3.5 직선 단면 폭 최소 **5.720 mm**(30.612, 29.394), C12.2 → C13.1 최소 **5.760 mm**(27.328, 29.185). 창 안 Bottom 15.94 mm², 섬 전체 Bottom 295.04 mm², G1 125.40 mm². U3.5·U3.6은 같은 섬 | **판단 불가** |
| U3-08 | 위와 같음 | "Place multiple vias under the device near VIN and PGND and near input capacitors to reduce parasitic inductance and improve thermal performance." | "multiple"을 "2개 이상"으로 읽음(이 읽기 말고 기준 없음). **U3 패드 묶음 안(IC 아래) 비아 0개.** VIN(`BAT_IN`) 비아(0.3 mm) 3 mm 안 0개·보드 전체에 0개. PGND 비아: U3.4 둘레 1개 (32.180, 28.500) 0.395 mm. 입력 커패시터 GND: C12.1 2 mm 안 2개(가장 가까운 0.729 mm (27.250, 32.660)), C13.2 1 mm 안 1개(0.511 mm (29.310, 31.800)) | **미준수** |
| U3-09 | [제조사 데이터시트] S1 p.3 Table 4-1 (PGND) | "Connect sensitive SS and FB returns to PGND at a single point." | U3.4·C15.2(SS 복귀)·R9.1(FB 복귀)은 모두 같은 GND 동박 섬(면 하나)이라 "한 점"인지 파일로 가릴 수 없음. U3.4 ↔ R9.1 2.715 mm, ↔ C15.2 4.451 mm. 가장 가까운 GND 비아: C15.2 0.671 mm (38.130, 32.310), R9.1 2.704 mm, U3.4 0.395 mm | **판단 불가** |
| U3-10a | [제조사 데이터시트] S1 p.17 §7.2.2.5 | "TI recommends using high-quality X5R or X7R input decoupling capacitors of 30 µF on the input voltage pin VIN." | VIN(`BAT_IN`)–GND: C12 15 µF/16 V(0805) + C13 100 nF → **공칭 합계 15.1 µF**(권장 30 µF의 절반). 유전체 종류·DC 바이어스 후 유효값은 파일에 없음 | **미준수** |
| U3-10b | [제조사 데이터시트] S1 p.3 Table 4-1 (VCC) / p.17 | "Bypass this pin with a 1-μF capacitor." / "A 1-µF ceramic capacitor is needed for the decoupling capacitor on the VCC pin." | C14 = 1 µF/25 V, U3.1(`N$C14.1`)–GND. 세라믹 여부는 파일에 없음 | **준수** |
| U3-10c | [제조사 데이터시트] S1 p.3 Table 4-1 (BST) | "Connect the bootstrap capacitor between BST and SW. TI recommends 0.1 μF." | C8 = 100 nF, C8.1 = `N$C8.1`(U3.7), C8.2 = `N$C8.2`(U3.8, SW) | **준수** |
| U3-10d | [제조사 데이터시트] S1 p.16 §7.2.2.4, Table 7-2 | "Please note these values are effective capacitance values which take into account the DC-bias applied on the capacitors." 표: VOUT 5.0 V, RLOWER 30 kΩ, RUPPER 220 kΩ, COUT MIN 44 / MAX 220 µF, CFF 10–100 pF | 출력(`VCC5V`)–GND: C16 100 nF + C17 22 µF(0805) → **공칭 합계 22.1 µF**. 권장은 *유효* 44 µF 이상이라 공칭값부터 모자라고, 5 V 바이어스를 받은 유효값은 더 작음 | **미준수** |
| U3-10e | 위와 같음 | 위 표의 CFF 10–100 pF (5.0 V) | C10 = 33 pF이 R8(220 kΩ)과 병렬. R8 220 kΩ / R9 30 kΩ도 표와 같음 | **준수** |
| U3-10f | 위와 같음 | 위 표의 LOUT MIN 1.5 / TYP 2.2 / MAX 4.7 µH (5.0 V) | L1 = `pio75-2r7mt`. 부품 번호의 "2R7"은 2.7 µH 표기로 보이지만 L1 데이터시트를 열어 보지 못함 | **판단 불가** (확인 필요) |
| U3-11 | [제조사 데이터시트] S1 p.22 §7.4.1 / p.5 §5.4 | "55-mm × 60-mm, four-layer PCB with 2-1-1-2 oz copper is used as example." / RθJA 89.6 °C/W, RθJA_effective(TI EVM) 44 °C/W | 예시 조건과 비교할 값이 파일에 없음: 동박 두께·적층 정보 없음, 보드 약 68.58 × 53.34 mm([파일 검증 문서 3.3절](PCBA_VERIFY_V1.1.md#33-외곽선창구멍)). 둘레(패드 묶음 + 6 mm) GND 면적: Top 185.71, G1 111.07, G2 201.82, Bottom 79.56 mm². 열 비아 없음(U3-08) | **판단 불가** |

U3-10a·U3-10d의 판정 근거인 값은 회로도 값(공칭)입니다. 유효 용량 계산은 하지 않았습니다. 이 표의 5 V 출력 용량 문제는 [파일 검증 문서 3.6절](PCBA_VERIFY_V1.1.md#36-r8r9와-u3-출력-전압)에서 "확인 필요"로 남겼던 항목이며, 표 7-2의 수치와 대조해 **미준수**로 정리합니다.

### 2.2 U2 LM74502DDFR + Q1 AOSP36326C (역접속 보호, Bottom)

문서 **[S3]** TI LM74502/LM74502H 데이터시트, SNOSDE5A (2021-12, 개정 2022-05), https://www.ti.com/lit/ds/symlink/lm74502.pdf · **[S4]** AOS AOSP36326C 데이터시트, Rev. 1.2 (2023-09), https://www.aosmd.com/pdfs/datasheet/AOSP36326C.pdf. 모두 2026-12-31에 원문을 열어 확인.

U2 CPL 중심 (27.889, 10.058), Q1 CPL 중심 (27.330, 20.244), 둘 다 Bottom·회전 180°. U2 핀 네트: 1 EN/UVLO·5 VS·8 SRC = `BAT_RAW+Power`, 2·7 = `GND`, 4 VCAP = `N$C3.1`, 6 GATE = `N$R5.2`. Q1: 1~3 소스 = `BAT_RAW+Power`, 4 게이트 = `N$Q1.4`, 5~8 드레인 = `BAT_SAFE+Power_IN`. [원본]

| 규칙 | 출처 | 원문 인용 | 측정 (좌표·층·네트) | 판정 |
| --- | --- | --- | --- | --- |
| U2-01a | [제조사 데이터시트] S3 p.19 §11.1 / p.3 Table 5-1 (VS) | "Place the input capacitor CIN of 0.1-μF minimum close to VS pin to ground." / "Connect a 100-nF capacitor across VS and GND pins." (값 부분) | C2 = 100 nF(`BAT_RAW`–GND), C1 = 1 µF. VS 핀 U2.5는 `BAT_RAW` | **준수** |
| U2-01b | 위와 같음 ("close to VS pin" 부분) | 위와 같음 | 같은 면(Bottom). U2.5(26.914, 11.318) ↔ C1.1(29.261, 13.640) **1.947 mm**, ↔ C2.1(29.261, 15.443) **3.382 mm**. GND 쪽: U2.2(28.214, 8.798) ↔ C1.2 3.738 mm, ↔ C2.2 5.542 mm | **판단 불가** |
| U2-02 | 위와 같음 §11.1 | "Connect GATE and SRC pin of LM74502, LM74502H close to the MOSFET's GATE and SOURCE pin." | GATE: U2.6(27.564, 11.318) ↔ R5.2 1.746 mm, R5.1 ↔ Q1.4(25.425, 17.644) 0.561 mm, U2.6 ↔ Q1.4 직접 **5.041 mm**. SRC: U2.8(28.864, 11.318) ↔ Q1.1(29.235, 17.644) **4.823 mm**, ↔ Q1.2 4.828 mm, ↔ Q1.3 5.050 mm | **판단 불가** |
| U2-03 | 위와 같음 | "Use thick traces for source and drain of the MOSFET to minimize resistive losses because the high current path of for this solution is through the MOSFET." | Q1.1~3·5~8과 U2.8은 모두 선 없이 Bottom 동박 영역(면) 위. Q1 둘레(X 23.581~31.080, Y 15.193~25.294) 창 안 Bottom 동박: 소스(`BAT_RAW`) 17.01 mm², 드레인(`BAT_SAFE`) 29.83 mm². 섬 전체 Bottom: 185.16 / 185.48 mm². 병목 위치는 [4절 H-05](#4-사람이-눈으로-확인할-항목) | **판단 불가** |
| U2-04 | 위와 같음 | "The charge pump capacitor across VCAP and VS pin must be kept away from the MOSFET to lower the thermal effects on the capacitance value." | C3(220 nF)와 Q1은 둘 다 Bottom. C3 패드 ↔ Q1 패드 가장 가까운 쌍 C3.1(27.480, 6.477) ↔ Q1.2 가장자리 간격 **9.664 mm**(중심 11.177 mm). U2.4 ↔ C3.1 1.218 mm, U2.5 ↔ C3.2 3.907 mm | **판단 불가** |
| U2-05 | 위와 같음 | "The GATE pin of the LM74502, LM74502H must be connected to the MOSFET gate with short trace. Avoid excessively thin and long running trace to the Gate Drive." | GATE 경로는 R5(10 Ω) 직렬. U2.6–R5.2 네트(`N$R5.2`) Bottom 선 4개 **폭 0.254 mm**, 길이 합 6.25 mm(45° 꺾임 4, 90° 0). R5.1–Q1.4 네트(`N$Q1.4`) 선 1개 폭 0.254 mm, 2.16 mm. 비아 없음 | **판단 불가** |
| U2-06 | [제조사 데이터시트] S3 p.15 §9.2.2.4 / [S4] p.2 | "CVCAP: minimum recommended value of VCAP (µF) ≥ 10 × Effective CISS(MOSFET) (µF), 0.22 μF is selected" / Ciss 542 pF | C3 = 220 nF ≥ 10 × 542 pF = 5.420 nF. (Ciss는 AOS 표의 VDS = 15 V 값, 유효값 보정 없음) | **준수** |
| U2-07 | [제조사 데이터시트] S4 p.2 주 A | "The value of RqJA is measured with the device mounted on 1in2 FR-4 board with 2oz. Copper, in a still air environment with T A =25°C. The value in any given application depends on the user's specific board design." (추출된 글자 그대로. RθJA의 θ가 q로 나옴) | 권장이 아니라 열저항 **측정 조건**. 1 in² = 645.16 mm², 2 oz. Q1 패드 묶음 + 6 mm 창 안 Bottom: `BAT_RAW` 25.83 mm², `BAT_SAFE` 76.55 mm²(섬 전체 185.16 / 185.48 mm²). 동박 두께 파일에 없음. Q1 아래 내층은 G1·G2 모두 GND 100.0 %(31.95 mm²) | **판단 불가** |

### 2.3 U1 QMI8658A (IMU, Top)

문서 **[S5]** QST QMI8658A 데이터시트, 문서 번호 13-52-25, Rev A (2022-06-20), Waveshare 배포본(88쪽), https://files.waveshare.com/upload/5/5f/QMI8658A_Datasheet_Rev_A.pdf, 2026-12-31 확인. 쪽은 PDF 쪽(인쇄 쪽 = PDF 쪽 − 1).

**이 문서에는 레이아웃·랜드 패턴·방열 지침이 없습니다.** 전체를 `layout`, `PCB`, `decoupl`, `bypass`, `land` 등으로 훑었을 때 나온 것은 외부 부품 표(1.7절)와 패키지 도면(17.1절, 그림 38)뿐입니다. PCB 응력에 관한 문장 두 곳(p.46 §5.10.6.13, p.73 §14.4)이 있으나 자이로 이득 복원 명령에 대한 주의이며 배치 규칙이 아닙니다. 그래서 U1의 **제조사 레이아웃 규칙은 없고**, 외부 부품 규칙 두 건과 일반 관행 두 건만 적습니다.

U1: CPL 중심 (42.062, 36.779), **Top**, 회전 90°. 패드 묶음 X 40.662~43.463, Y 35.129~38.430. 핀 네트: 5 VDDIO·8 VDD = `VDD3V3`, 6·7 GND = `GND`, 13 SCL, 14 SDA. [원본]

| 규칙 | 출처 | 원문 인용 | 측정 (좌표·층·네트) | 판정 |
| --- | --- | --- | --- | --- |
| U1-01a | [제조사 데이터시트] S5 PDF p.13 (인쇄 p.12) §1.7 Table 4, 그림 9 | "Cp1 Capacitor Capacitance 100 nF / Cp2 Capacitor Capacitance 100 nF" (그림 9: Cp1은 VDDIO–GND, Cp2는 VDD–GND) | VDDIO(U1.5)·VDD(8)는 모두 `VDD3V3`. 100 nF 커패시터 C5, C6이 U1과 같은 면(Top)에 있음: **C5** (44.704, 35.585) ↔ U1.5 **0.689 mm**, ↔ U1.8 1.439 mm. **C6** (43.524, 39.446) ↔ U1.8 **0.465 mm**, ↔ U1.5 2.425 mm. 10 µF C4·C7(Top)도 같은 네트 | **준수** |
| U1-01b | 위와 같음 (표 4 주 4) | "Rpu ... Resistance 2KΩ ~ 10 kΩ" | SDA(U1.14)·SCL(U1.13) 풀업 R2·R3 = 4.7 kΩ, 반대쪽 `VDD3V3`. U1.14 ↔ R2.1 1.568 mm, U1.13 ↔ R3.1 1.568 mm | **준수** |
| U1-02 | [일반 관행] | (제조사 문구 아님) 센서 아래 내층은 끊김 없는 GND면, 칩 둘레에 열원·응력원을 두지 않음 | U1 패드 묶음 아래(9.24 mm²): **G2 GND 100.0 %**, **G1 GND 0.0 %**(`VDD3V3` 7.56 mm², `VCC5V` 1.16 mm²). 패드 묶음 + 3 mm(81.84 mm²): G2 GND 99.4 %, G1 GND 0.9 % | **판단 불가** |
| U1-03 | [일반 관행] | (제조사 문구 아님) | U1 패드 묶음과의 가장자리 간격: U3 8.585 mm, **L1 5.386 mm**, **Q3 5.328 mm**, Q1 15.851 mm, U2 25.934 mm(모두 Bottom). 보드 가장자리까지 왼쪽 40.662, 오른쪽 25.119, 아래 35.157, 위 14.885 mm. 고정 구멍 3개까지 22.577~35.591 mm | **판단 불가** |

### 2.4 Q3 AMS1117-3.3 (LDO, Bottom, SOT-89 풋프린트)

문서 **[S6]** AMS AMS1117 1A LDO 데이터시트(AMS 사 `ds1117.pdf`, 8쪽, 문서 번호·개정·날짜 표기 없음), http://www.advanced-monolithic.com/pdf/ds1117.pdf, 2026-12-31 확인. 쪽은 PDF 쪽입니다(인쇄 쪽 번호 없음).

**주의:** 이 문서의 패키지는 SOT-223·TO-252·SO-8뿐이고 **SOT-89 도면이 없습니다.** Q3의 핀 대응(1 GND, 2 VOUT=탭, 3 VIN)은 SOT-223 번호를 SOT-89에 적용한 것이라 근거가 약합니다([파일 검증 문서 3.2절](PCBA_VERIFY_V1.1.md#32-거버드릴--회로도)). 아래 판정은 모두 이 가정 위에 있습니다.

Q3: CPL 중심 (38.268, 45.695), Bottom, 회전 180°. 핀 네트: 1 = `GND`, 2(탭, VOUT) = `VDD3V3`, 3(VIN) = `VCC5V`. 패드 묶음 X 36.022~41.551, Y 43.757~47.632. [원본]

| 규칙 | 출처 | 원문 인용 | 측정 (좌표·층·네트) | 판정 |
| --- | --- | --- | --- | --- |
| Q3-01 | [제조사 데이터시트] S6 PDF p.4 "Stability" | "The circuit design used in the AMS1117 series requires the use of an output capacitor as part of the device frequency compensation. The addition of 22µF solid tantalum on the output will ensure stability for all operating conditions." | 출력(`VDD3V3`)–GND 커패시터 8개, 공칭 합계 30.5 µF. 탭 가까운 순: **C18** 10 µF(Bottom, 가장자리 0.392 mm), C19 100 nF(2.322 mm), C7 10 µF(Top, 3.040 mm), C6 100 nF, C5 100 nF, C4 10 µF(9.079 mm), C9, C11. 종류(탄탈/세라믹)·ESR은 파일에 없음. 이 문서에는 ESR 범위 수치가 없음(확인 필요) | **판단 불가** |
| Q3-02 | [제조사 데이터시트] S6 PDF p.5 "Thermal Considerations", Table 1 | "The heat dissipation capability of the PC board and its copper traces is used as a heat sink for the device." / 표 1(1/16" FR-4, 1 oz): 위쪽 100 mm² + 뒷면 2500 mm² → 80 °C/W, 225 + 2500 → 65, 1000 + 1000 → 60, 1000 + 2500 → 55 | 표의 "위쪽"은 탭이 붙은 면. 탭(Q3.2, `VDD3V3`) Bottom 동박: 섬 전체 **46.58 mm²**, 패드 묶음 + 3 mm 창 안 30.74 mm², + 6 mm 창 안 37.95 mm². 표의 가장 작은 행(100 mm²)보다 작아 표로 값을 읽을 수 없음. 부하 전류(= 소비 전력 (5 − 3.3) V × I)는 파일에 없음 → 확인 필요 | **판단 불가** |
| Q3-03 | 위와 같음 p.5 | "Experiments have shown that the heat spreading copper layer does not need to be electrically connected to the tab of the device. The PC material can be very effective at transmitting heat between the pad area, attached to the pad of the device, and a ground plane layer either inside or on the opposite side of the board." | Q3.2 패드(10.96 mm²) 안 비아 0개. `VDD3V3` 비아 1 mm 안 2개·3 mm 안 4개, 가장 가까운 0.140 mm (41.630, 46.810). 탭 아래 내층: G2 GND 99.5 %, G1은 GND 0 %이고 `VDD3V3` 4.50 mm² + `VCC5V` 5.47 mm². G1 `VDD3V3` 섬은 875.20 mm². 열 경로의 실제 모양은 [4절 H-08](#4-사람이-눈으로-확인할-항목) | **판단 불가** |
| Q3-04 | 위와 같음 p.5 | "In the case of fixed voltage devices the top of R1 is connected Kelvin internally, and the ground pin can be used for negative side sensing." (ADJ 핀·분압 저항 연결 권장) | Q3은 고정 3.3 V형이라 ADJ 핀·R1/R2 규칙이 적용되지 않음 | **해당 없음** |

### 2.5 SN1 SN74LVC1G126 (Bottom)

문서 **[S8]** TI SN74LVC1G126 데이터시트, SCES224S (1999-04, 개정 2026-08), https://www.ti.com/lit/ds/symlink/sn74lvc1g126.pdf, 2026-12-31 확인. 같은 문구가 SN74LVC1G125(**[S7]**, SCES223U, 개정 2026-08, p.14)에도 있습니다.

SN1: CPL 중심 (52.394, 45.679), Bottom, 회전 90°. 핀 네트: 1 OE = `TXEN`, 2 A = `TX0`, 3 GND, 4 Y = `SIGNAL`, 5 VCC = `VDD3V3`. [원본]

| 규칙 | 출처 | 원문 인용 | 측정 (좌표·층·네트) | 판정 |
| --- | --- | --- | --- | --- |
| SN1-01a | [제조사 데이터시트] S8 p.15 §8.3 | "For the SN74LVC1G126, a 0.1μF bypass capacitor is recommended." | C9 = 100 nF(`VDD3V3`–GND). 회로도 값 기준. 회로도 부품 라이브러리 칸에는 "10nF (103) 10% 50V"가 함께 적혀 있어 **실제 값은 확인 필요** | **준수** |
| SN1-01b | 위와 같음 §8.4.1 | "Place near the positive supply terminal of the device" | C9(52.919, 42.951) ↔ SN1.5(53.594, 44.729) 가장자리 간격 **0.875 mm**(중심 1.778 mm). 다음으로 가까운 커패시터는 C11 7.380 mm | **판단 불가** |
| SN1-01c | 위와 같음 | "Provide an electrically short ground return path" | SN1.3(51.194, 46.629) ↔ C9 GND 패드 **2.775 mm**. SN1.3 둘레 GND 비아 1 mm 안 2개, 가장 가까운 0.302 mm (50.290, 46.580) | **판단 불가** |
| SN1-01d | 위와 같음 | "Use wide traces to minimize impedance" | SN1.5·C9 패드에 닿는 선 폭 **0.254 mm**(C9.1 3개, C9.2 2개, SN1.5 1개). C9.2·SN1.3은 Bottom GND 동박 영역(면) 위 | **판단 불가** |
| SN1-01e | 위와 같음 | "Keep the device, capacitors, and traces on the same side of the board whenever possible" | SN1, C9, 이 둘을 잇는 선 모두 Bottom | **준수** |
| SN1-02a | 위와 같음 "Signal trace geometry" | "8mil to 12mil trace width" | 8 mil = 0.203 mm, 12 mil = 0.305 mm. SN1.1 `TXEN`·SN1.2 `TX0`에 닿는 선 폭 **0.152 mm**(6 mil, 네트 전체 선 7개·8개 모두 0.152 mm). SN1.4 `SIGNAL`: 0.152 mm 2개, 0.254 mm 26개. 예: (52.324, 45.923)→(52.324, 47.269) Bottom 0.152 mm | **미준수** |
| SN1-02b | 위와 같음 | "Lengths less than 12cm to minimize transmission line effects" | 네트 선 중심선 길이 합: `TXEN` 15.59 mm, `TX0` 17.62 mm, `SIGNAL` 99.96 mm(6핀 네트 전체의 합, 상한값) | **준수** |
| SN1-02c | 위와 같음 | "Avoid 90° corners for signal traces" | `TXEN` 네트에 90° 꺾임 1곳 **(51.194, 44.729)**(SN1.1 패드 중심, Bottom). `TX0`·`SIGNAL` 0곳(45° 10 / 25) | **미준수** |
| SN1-02d | 위와 같음 | "For traces longer than 12cm • Use impedance controlled traces • Source-terminate using a series damping resistor near the output • Avoid branches; buffer each signal that must branch separately" | 12 cm 넘는 신호선 없음(SN1-02b) | **해당 없음** |
| SN1-03a | 위와 같음 | "Use an unbroken ground plane below signal traces" | Bottom 신호선(`TXEN` 1.50 mm², `TX0` 2.89 mm², `SIGNAL` 1.78 mm²) 아래 바로 옆 G2의 GND 비율 **90.4 / 94.5 / 93.0 %**. GND가 아닌 곳은 그 신호 자신의 비아 둘레뿐: `TXEN` (51.740~52.220, 44.650~44.810)·(58.220~58.700, 44.680~44.830), `TX0` (60.900~61.050, 49.760~50.840), `SIGNAL` (52.730~53.260, 46.510~46.760). 신호 층 이동 때 복귀 경로는 [4절 H-09](#4-사람이-눈으로-확인할-항목) | **판단 불가** |
| SN1-03b | 위와 같음 | "Flood fill areas around signal traces with ground" | 패드 묶음 + 3 mm 창(82.65 mm²) Bottom: GND 45.81 mm²(55.4 %), 다른 네트 12.17 mm², 동박 없음 24.66 mm² | **판단 불가** |
| SN1-04 | 위와 같음 | "Parallel traces must be separated by at least 3x dielectric thickness" | 유전체 두께를 모름(적층 정보 없음, 확인 필요). 같은 층(Bottom) 최소 간격: `TXEN`↔`TX0` 0.450 mm, `TXEN`↔`SIGNAL` 0.450 mm, `TX0`↔`SIGNAL` **0.210 mm** | **판단 불가** |

### 2.6 SN2 SN74LVC1G125 (Bottom)

문서 **[S7]** TI SN74LVC1G125 데이터시트, SCES223U (1999-04, 개정 2026-08), https://www.ti.com/lit/ds/symlink/sn74lvc1g125.pdf, 2026-12-31 확인. 규칙 문구는 SN1과 같고 쪽은 p.14입니다(§8.3, §8.4.1). 바이패스 문구만 "For the SN74LVC1G125, a 0.1μF bypass capacitor is recommended."로 다릅니다.

SN2: CPL 중심 (58.807, 45.720), Bottom, 회전 90°. 핀 네트: 1 /OE = `TXEN`, 2 A = `SIGNAL`, 3 GND, 4 Y = `RX0`, 5 VCC = `VDD3V3`. [원본]

| 규칙 | 출처 | 원문 인용 | 측정 (좌표·층·네트) | 판정 |
| --- | --- | --- | --- | --- |
| SN2-01a | [제조사 데이터시트] S7 p.14 §8.3 | "For the SN74LVC1G125, a 0.1μF bypass capacitor is recommended." | C11 = 100 nF(`VDD3V3`–GND). 라이브러리 칸에 "10nF (103) 10% 50V"가 함께 있어 실제 값 확인 필요 | **준수** |
| SN2-01b | 위와 같음 §8.4.1 | "Place near the positive supply terminal of the device" | C11(62.778, 44.729) ↔ SN2.5(60.007, 44.770) 가장자리 간격 **0.967 mm**(중심 2.071 mm) | **판단 불가** |
| SN2-01c | 위와 같음 | "Provide an electrically short ground return path" | SN2.3(57.607, 46.670) ↔ C11 GND 패드 **4.879 mm**. SN2.3 둘레 GND 비아 1 mm 안 3개, 가장 가까운 0.341 mm (58.550, 46.660) | **판단 불가** |
| SN2-01d | 위와 같음 | "Use wide traces to minimize impedance" | C11.1·C11.2 닿는 선 폭 **0.254 mm**(3개·2개), SN2.5·SN2.3 0.254 mm 각 1개. C11 두 패드·SN2.5·SN2.3은 Bottom 동박 영역(면)에도 걸려 있음 | **판단 불가** |
| SN2-01e | 위와 같음 | "Keep the device, capacitors, and traces on the same side of the board whenever possible" | SN2, C11, 잇는 선 모두 Bottom | **준수** |
| SN2-02a | 위와 같음 | "8mil to 12mil trace width" | SN2.1 `TXEN`·SN2.4 `RX0` 닿는 선 폭 **0.152 mm**(6 mil, `RX0` 선 4개 모두 0.152 mm), SN2.2 `SIGNAL` 닿는 선 0.254 mm 1개(네트에는 0.152 mm 2개). 예: (62.040, 46.685)→(62.040, 47.994) Bottom 0.152 mm | **미준수** |
| SN2-02b | 위와 같음 | "Lengths less than 12cm to minimize transmission line effects" | `TXEN` 15.59 mm, `SIGNAL` 99.96 mm(네트 전체 합), `RX0` 6.73 mm | **준수** |
| SN2-02c | 위와 같음 | "Avoid 90° corners for signal traces" | SN2에 닿는 `RX0`·`SIGNAL`에는 90° 꺾임 0곳. `TXEN` 네트의 1곳 (51.194, 44.729)는 SN1.1 패드 중심이라 SN1-02c에서 셈 | **준수** |
| SN2-02d | 위와 같음 | "For traces longer than 12cm ..." | 12 cm 넘는 신호선 없음 | **해당 없음** |
| SN2-03a | 위와 같음 | "Use an unbroken ground plane below signal traces" | Bottom 신호선(`TXEN` 1.50 mm², `SIGNAL` 1.78 mm², `RX0` 1.15 mm²) 아래 바로 옆 G2의 GND 비율 **90.4 / 93.0 / 86.1 %**. GND가 아닌 곳은 그 신호 자신의 비아 둘레: `RX0` (63.440~63.590, 49.760~50.840) 등. 복귀 경로는 [4절 H-10](#4-사람이-눈으로-확인할-항목) | **판단 불가** |
| SN2-03b | 위와 같음 | "Flood fill areas around signal traces with ground" | 패드 묶음 + 3 mm 창(82.56 mm²) Bottom: GND 56.03 mm²(67.9 %), 다른 네트 10.46 mm², 동박 없음 16.06 mm² | **판단 불가** |
| SN2-04 | 위와 같음 | "Parallel traces must be separated by at least 3x dielectric thickness" | 유전체 두께 모름. 같은 층(Bottom) 최소 간격: `TXEN`↔`SIGNAL` 0.450 mm, `TXEN`↔`RX0` 1.632 mm, `SIGNAL`↔`RX0` 1.471 mm | **판단 불가** |

### 2.7 열어 보지 못해 규칙을 만들지 않은 문서 (확인 필요)

| 대상 | 이유 |
| --- | --- |
| QMI8658A 레이아웃·랜드 패턴 지침 | 확인한 데이터시트(Rev A)에 없음. QST의 별도 응용 노트가 있는지는 이 검토에서 찾아 열지 않았음. 확인 필요 |
| LM74502 EVM 설명서·응용 노트 | 이 검토에서 찾아 열지 않았음. 데이터시트의 레이아웃 예(그림 11-1, p.20)는 그림이라 수치를 읽지 않았음 |
| AMS1117 SOT-89 버전 데이터시트 | 확인한 AMS 문서에 SOT-89가 없음. 해당 패키지의 열저항·핀 배치는 확인 필요 |
| AOSP36326C 레이아웃·열 응용 노트 | 데이터시트에는 열저항 측정 조건뿐. 응용 노트는 열어 보지 않음 |
| L1 `pio75-2r7mt`, F1~F3, 그 밖의 부품 데이터시트 | 이 검토 대상이 아님. L1은 U3-10f에서 "확인 필요" |
| TPS566238 EVM 설명서의 레이아웃 그림 5-1~5-5 | 그림이라 글만 읽음. 그림에서 규칙을 만들지 않았음 |
| TI 일반 응용 노트(벅 컨버터 레이아웃 등) | 열어 보지 않음. 규칙을 만들지 않았음 |

## 3. 미준수 항목과 개선안

### 3.1 미준수 항목 (우선순위 순)

영향은 데이터시트가 말하는 범위까지만 적고, 그 너머는 [추정]으로 표시했습니다. 개선안은 자체 레이아웃에 넣을 것이며, 제조사 문구에서 나온 부분과 일반 관행을 구분했습니다.

| 순위 | 규칙 | 측정 | 영향 | 자체 레이아웃 개선안 |
| --- | --- | --- | --- | --- |
| 1 | U3-10d 출력 커패시터 용량 | 공칭 22.1 µF(C17 22 µF + C16 100 nF). 권장 유효 44~220 µF | 표 7-2는 권장 부품 범위이며, 이 범위 밖의 동작을 보증한다는 문구는 없음. 5 V 바이어스를 받은 유효값은 공칭보다 더 작음 [제조사]. 5 V 출력의 리플·부하 응답이 나빠지거나 불안정해질지는 측정 필요 [추정] | 유효 44 µF 이상이 되도록 출력 커패시터를 늘리고(예: 22 µF급 여러 개, DC 바이어스 감소를 감안한 정격·유전체 선택) L1 출력 쪽에 모음 [제조사 표 7-2 + 일반 관행]. 배치는 U3-04의 PGND 비아와 함께 설계 |
| 2 | U3-10a 입력 커패시터 용량 | 공칭 15.1 µF(C12 15 µF/16 V + C13 100 nF). 권장 30 µF | 입력 리플 전류 처리·입력 전압 변동이 권장보다 불리 [제조사]. 16 V 정격 0805 15 µF는 7.4~8.4 V 바이어스에서 유효값이 더 작을 수 있음 [추정] | 유효 30 µF 이상으로 늘리고 VIN 핀 가까이(U3-02a의 0.830 mm 수준)에 두며, 모두 U3와 같은 면에 |
| 3 | U3-08 IC 아래·VIN·PGND 둘레 비아 | IC 아래 0개, `BAT_IN` 비아(0.3 mm) 보드 전체 0개, PGND 비아 U3.4 둘레 1개 | "parasitic inductance 감소와 방열 개선"을 위한 비아가 없음 [제조사]. VIN은 Bottom 동박 하나로만 U3에 공급되고 G1의 `BAT_IN`(125.40 mm²)으로 내려가는 비아가 U3 둘레에 없음. 고리 인덕턴스·열 경로에 미치는 영향은 측정 필요 [추정] | U3.4 PGND 핀 옆과 각 입력 커패시터 GND 패드 옆에 GND 비아를 2개 이상 두고, `BAT_IN` 입력 커패시터 패드에서 G1 `BAT_IN` 면으로 가는 비아를 둠(공급 전류에 맞는 개수는 별도 계산) [제조사 문구 + 일반 관행] |
| 4 | U3-05c BST 배선 폭 | 선 4개 모두 0.254 mm. 권장 15 mil = 0.381 mm | 배선 기생 인덕턴스가 권장보다 큼 [제조사]. 영향 크기는 측정 필요 | BST 배선을 0.381 mm 이상으로, 가능한 한 짧게(현재 U3.7 ↔ C8.1 2.050 mm) |
| 5 | SN1-02a / SN2-02a 신호선 폭 | `TXEN`·`TX0`·`RX0` 0.152 mm(6 mil), `SIGNAL` 일부 0.152 mm. 권장 8~12 mil | TI가 신호 무결성을 위해 적은 일반 지침. 이 보드의 신호는 UART/제어선이라 영향은 작을 것 [추정] | 신호선은 0.203~0.305 mm로 통일. 0.152 mm는 제조 공차 여유도 작음 [일반 관행] |
| 6 | SN1-02c `TXEN` 90° 꺾임 | (51.194, 44.729) 1곳 | 같은 이유로 영향 작음 [추정] | 45°로 꺾음 |

### 3.2 판단 불가 중 측정값이 눈에 띄는 것 (참고, 판정 아님)

수치 기준이 없어 판정하지 않았지만, 자체 레이아웃에서는 먼저 확인할 만한 값입니다. 이 목록은 합격·불합격이 아니라 **눈으로 볼 우선순위**입니다.

| 규칙 | 측정값 | 이유 | 자체 레이아웃에서 |
| --- | --- | --- | --- |
| U3-04 | 출력 커패시터 GND 패드 C17.1·C16.2 둘레 3 mm 안에 GND 비아 0개, 가장 가까운 것 7.939 / 8.012 mm. U3.4와의 간격 14.452 / 16.671 mm | 데이터시트는 "enough vias ... as close to the output pin as possible"를 요구. 출력 전류의 복귀 경로가 Bottom 동박을 길게 돌 수 있음 [추정] | 출력 커패시터 GND 패드 옆에 비아 여러 개, 복귀 경로는 H-02로 확인 |
| U3-03b | SW 동박 목 최소 단면 폭 0.420 mm (31.690, 31.095), U3.8 ↔ L1.1 3.821 mm | "wide plane" 요구. U3.8 패드(0.35 mm 폭) 바로 위의 좁은 부분 | SW 동박은 폭을 넓히되 면적은 EMI를 위해 최소로 [제조사 문구 + 일반 관행] |
| U3-02a | C12(15 µF)가 VIN 핀에서 2.738 mm, C13(100 nF)이 0.830 mm. PGND 쪽은 C12.1 4.085 mm, C13.2 2.174 mm | 가장 큰 입력 커패시터가 가장 멀다 | 큰 용량 커패시터를 VIN·PGND 핀에 가장 가깝게 |
| U2-04 | C3(VCAP)와 Q1 사이 9.664 mm | 권장 방향("kept away")과 일치하는 측정값 | 현 배치 유지 가능 |
| U2-02 / U2-05 | U2.6(GATE) ↔ Q1.4 5.041 mm, GATE 선 폭 0.254 mm, 길이 합 약 8.4 mm | 권장은 "short trace" | R5를 Q1 게이트 가까이에 둔 현 배치(0.561 mm)는 유지하고, U2를 Q1 쪽으로 당기는 것을 검토 |
| Q3-02 | 탭 동박 Bottom 46.58 mm² | AMS 표 1의 가장 작은 면적(100 mm²)보다 작음 | 부하 전류를 확인한 뒤 탭 구리 면적·내층 열 경로를 설계 |
| U1-02 / U1-03 | U1 아래 G1은 GND가 아닌 전원면. L1 5.386 mm, Q3 5.328 mm | 열원과 가까움 | IMU는 열원에서 멀리, 아래 GND면 유지 [일반 관행] |

## 4. 사람이 눈으로 확인할 항목

전류 고리·GND 면 끊김·복귀 경로·열 경로는 파일에서 면적과 거리는 재도 **모양과 흐름**은 판단할 수 없습니다. 아래 영역을 거버 뷰어로 열거나 명령으로 층·네트별 동박과 비아 목록을 보세요(명령은 저장소 최상위에서). 영역은 해당 부품 패드 묶음 + 1.5 mm입니다.

| 번호 | 항목 | 볼 것 | 영역 (거버 원점 mm) |
| --- | --- | --- | --- |
| H-01 | U3 입력 전류 고리 (BAT_IN → C12·C13 → GND → U3 PGND) | VIN 핀–입력 커패시터–PGND 핀의 고리 면적, 고리가 지나는 층·비아 | X 25.00~34.69, Y 26.92~33.43 mm |
| H-02 | U3 SW 노드 → L1 → 출력 커패시터 → PGND 복귀 | SW 동박의 모양, 인덕터에서 C16·C17 GND 패드를 지나 U3.4 PGND로 돌아오는 경로 | X 26.57~36.78, Y 27.40~49.22 mm |
| H-03 | U3 FB 분압(R8·R9·C10)과 SS(C15) 배선 | FB 선이 SW·BST 동박 근처를 지나는지, 층 사이에서 겹치는지, SS·FB 복귀가 PGND에 한 점으로 이어지는지 | X 29.19~41.14, Y 24.72~34.36 mm |
| H-04 | U3 방열: 패드 아래·둘레의 GND 동박과 열 비아 | 열 비아 배치, 패드 아래 내층 GND의 끊김 | X 25.19~38.69, Y 23.40~36.40 mm |
| H-05 | U2·Q1 전원 경로 (CN1 → Q1 → BAT_SAFE) 와 GATE 배선 | 전류가 지나는 동박 폭·병목, GATE 선이 전류 경로와 나란히 가는지, 소스 감지(SRC) 연결 위치 | X 23.32~31.26, Y 6.75~25.29 mm |
| H-06 | U2 VCAP 커패시터 C3 위치와 Q1의 열 | C3와 Q1 사이 열 경로, C3 아래 구리 | X 23.58~31.08, Y 4.43~25.29 mm |
| H-07 | U1 주변 내층 GND 면과 I2C 복귀 경로 | U1 아래 GND 면 끊김, SDA·SCL 선이 지나는 면 아래의 GND, 열원(U3·L1)과의 간격 | X 34.59~44.96, Y 33.63~39.93 mm |
| H-08 | Q3 방열 구리와 탭 아래 비아 | 탭 구리의 실제 모양, 열이 내층·반대면으로 빠지는 경로 | X 30.52~47.05, Y 38.26~53.13 mm |
| H-09 | SN1 신호선(TXEN·TX0·SIGNAL)과 바이패스 C9 | 신호선 아래 GND 면 끊김, 바이패스 커패시터 GND 복귀 경로 | X 49.09~55.70, Y 40.90~48.48 mm |
| H-10 | SN2 신호선(TXEN·SIGNAL·RX0)과 바이패스 C11 | 신호선 아래 GND 면 끊김, 바이패스 커패시터 GND 복귀 경로 | X 55.51~65.48, Y 42.68~48.52 mm |

```sh
# H-01
python3 -I PCBA/order/V1.1/verify_v1_1.py --region 25.00 26.92 34.69 33.43
# H-02
python3 -I PCBA/order/V1.1/verify_v1_1.py --region 26.57 27.40 36.78 49.22
# H-03
python3 -I PCBA/order/V1.1/verify_v1_1.py --region 29.19 24.72 41.14 34.36
# H-04
python3 -I PCBA/order/V1.1/verify_v1_1.py --region 25.19 23.40 38.69 36.40
# H-05
python3 -I PCBA/order/V1.1/verify_v1_1.py --region 23.32 6.75 31.26 25.29
# H-06
python3 -I PCBA/order/V1.1/verify_v1_1.py --region 23.58 4.43 31.08 25.29
# H-07
python3 -I PCBA/order/V1.1/verify_v1_1.py --region 34.59 33.63 44.96 39.93
# H-08
python3 -I PCBA/order/V1.1/verify_v1_1.py --region 30.52 38.26 47.05 53.13
# H-09
python3 -I PCBA/order/V1.1/verify_v1_1.py --region 49.09 40.90 55.70 48.48
# H-10
python3 -I PCBA/order/V1.1/verify_v1_1.py --region 55.51 42.68 65.48 48.52
```


위 영역 안에서 특히 볼 곳:

- **H-02:** 출력 커패시터 C16.2(30.223, 47.168)·C17.1(29.667, 45.085)의 GND가 Bottom 동박을 따라 U3.4(32.193, 29.445)로 돌아가는지, 아니면 비아(가장 가까운 것 (38.360, 44.190))를 통해 G2로 가는지.
- **GND 면 끊김:** U3 아래 G2는 100 %이지만 G1은 `VCC5V`면(X 30.690~33.190, Y 28.900~30.120). G1에 동박이 없는 곳 두 군데(U3 둘레 창에서 1.64 mm², X 27.690~36.190, Y 25.900~27.340와 2.07 mm², X 27.690~36.190, Y 30.010~33.900)도 확인. 보고서 `[U3-01]`.
- **SN 신호 비아:** `TXEN`·`SIGNAL`·`RX0`·`TX0`이 층을 바꾸는 비아 둘레의 G2 끊김(SN1-03a·SN2-03a의 좌표) 근처에 GND 비아가 있는지.
- **I2C(U1):** SDA·SCL이 지나는 Top 배선 아래 G1은 `VDD3V3`면이라 GND 복귀는 G2까지 두 층 건너뜀. 복귀 경로를 눈으로 확인.

## 5. 이 검토의 한계

- **PcbDoc·풋프린트 라이브러리가 없습니다.** 패드는 솔더마스크 개구(거버)에서 읽었고, 동박 패드 크기·솔더마스크 확장량은 알 수 없습니다. 핀-패드 대응의 근거는 [파일 검증 문서 3.2절](PCBA_VERIFY_V1.1.md#32-거버드릴--회로도)과 같습니다.
- **CN2와 Q3의 핀 대응은 약합니다.** Q3 판정은 SOT-223 번호를 SOT-89에 적용한 가정 위에 있습니다.
- **적층·동박 두께를 모릅니다.** 층 순서는 거버 파일 이름(`.GTL .G1 .G2 .GBL`)을 위→아래로 읽은 것이며 [추정], "바로 옆 내층"은 이 읽기에 의존합니다. 유전체 두께·동박 oz가 없어 SN-04(유전체의 3배 간격)와 열 규칙(2 oz 조건)은 판정할 수 없습니다.
- **DRC가 아닙니다.** 최소 간격·폭·환형 링은 검사하지 않았습니다.
- **측정 방식의 한계.** 동박은 0.01 mm 격자에 칠해 셉니다. 배선 폭은 거버의 선 객체 폭이며, 면(폴리곤)으로 된 연결의 폭은 "직선 단면(근사)"으로만 적었습니다. 두 패드를 잇는 직선 위에서 수직으로 잰 값이라 L자나 곡선 경로에서는 틀릴 수 있고, 직선이 동박을 벗어나는 표본 수를 함께 적었습니다. 전류 경로의 실제 병목은 [4절](#4-사람이-눈으로-확인할-항목)에서 눈으로 보세요.
- **"비아"는 지름 0.3 mm 구멍만** 셉니다. 관통 부품의 도금 구멍은 포함하지 않으므로 `BAT_IN`에는 비아가 없어도 관통 구멍으로 층이 이어져 있습니다(G1 125.40 mm²).
- **창·둘레 반경은 보고용 선택값**입니다(비아 반경 1·2·3 mm, 창 3·6 mm, 빈 곳 개별 표시 1 mm² 이상). 판정 기준이 아닙니다.
- **전기 사양은 보지 않았습니다.** 커패시터 정격·유전체, 5 V 레일 부하, 배터리 전류 등은 이 문서의 범위 밖입니다.
- **회로도 값 불일치 한 가지:** C9·C11은 회로도 값이 100 nF인데 라이브러리 칸에 "10nF (103) 10% 50V"가 함께 적혀 있습니다. 실제 부품 값은 확인 필요입니다.

## 6. 다시 실행하는 방법

저장소 최상위에서:

```sh
python3 -I PCBA/order/V1.1/layout_review_v1_1.py --self-test   # 코드 시험 (합성 입력 + 공개 파일의 고정 사실)
python3 -I PCBA/order/V1.1/layout_review_v1_1.py               # layout_review_report.txt 다시 만들기
python3 -I PCBA/order/V1.1/layout_review_v1_1.py --check       # 커밋된 보고서와 바이트 비교
python3 -I PCBA/order/V1.1/verify_v1_1.py --region X1 Y1 X2 Y2 # 사각 영역 조회 (4절의 명령)
```

같은 입력이면 출력은 바이트까지 같습니다. 보고서 0절에 입력 파일(`verify_v1_1.py` 포함)의 SHA-256이 있습니다. `verify_v1_1.py`와 `verify_report.txt`는 수정하지 않았고, 두 스크립트 모두 `__pycache__`를 만들지 않습니다.

## 7. 출처

모두 2026-12-31에 원문을 열어 쪽과 문구를 확인했습니다(PDF를 내려받아 텍스트로 변환해 확인).

| 번호 | 문서 | 번호·판 | URL |
| --- | --- | --- | --- |
| S1 | TI TPS566231/TPS566238 데이터시트 | SLUSDQ7B, 2020-05, 개정 2023-12 | https://www.ti.com/lit/ds/symlink/tps566238.pdf |
| S2 | TI TPS566238 EVM 사용자 설명서 | SLUUC75B, 2020-05, 개정 2021-06 | https://www.ti.com/lit/ug/sluuc75b/sluuc75b.pdf |
| S3 | TI LM74502/LM74502H 데이터시트 | SNOSDE5A, 2021-12, 개정 2022-05 | https://www.ti.com/lit/ds/symlink/lm74502.pdf |
| S4 | AOS AOSP36326C 데이터시트 | Rev. 1.2, 2023-09 | https://www.aosmd.com/pdfs/datasheet/AOSP36326C.pdf |
| S5 | QST QMI8658A 데이터시트 (Waveshare 배포본) | 13-52-25 Rev A, 2022-06-20 | https://files.waveshare.com/upload/5/5f/QMI8658A_Datasheet_Rev_A.pdf |
| S6 | AMS AMS1117 데이터시트 | 번호·개정·날짜 표기 없음 | http://www.advanced-monolithic.com/pdf/ds1117.pdf |
| S7 | TI SN74LVC1G125 데이터시트 | SCES223U, 1999-04, 개정 2026-08 | https://www.ti.com/lit/ds/symlink/sn74lvc1g125.pdf |
| S8 | TI SN74LVC1G126 데이터시트 | SCES224S, 1999-04, 개정 2026-08 | https://www.ti.com/lit/ds/symlink/sn74lvc1g126.pdf |

입력 파일: `PCBA/ProductionDocuments/GeberFile/` 아래 거버·드릴, `PCBA/ArduinoUnoQV1.1.SchDoc`, 원본 CPL. 읽기만 했습니다.

## 8. 변경 기록

- 2026-12-31: 초안 작성 (이슈 #30). 원본 파일, 기존 주문용 파일, KiCad 프로젝트, `verify_v1_1.py`와 `verify_report.txt`는 수정하지 않았습니다.
