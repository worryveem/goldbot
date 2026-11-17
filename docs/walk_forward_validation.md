# Walk-Forward Validation, kiểm định Diebold–Mariano và cổng tối ưu có điều kiện (Prompt #8)

Tài liệu này giải thích bước 07 (`scripts/07_walk_forward.py`) và bước 08
(`scripts/08_optimize_models.py`). Code nằm trong `src/gold_forecast/walk_forward/`, cấu hình
trong `configs/walk_forward.yaml`, kết quả trong `artifacts/walk_forward/`.

Mục tiêu của bước này là **kiểm chứng**, không phải làm mô hình tốt hơn bằng mọi giá: các
cấu hình đã chọn ở Prompt #5/#6 có thắng Naive một cách *ổn định* và *có ý nghĩa thống kê*
qua nhiều giai đoạn thị trường hay không.

---

## 1. Walk-Forward Validation là gì

Thay vì một lần chia train/validation/test, ta lặp lại nhiều lần quy trình "huấn luyện trên
quá khứ → dự báo một khoảng tương lai chưa thấy". Mỗi lần là một **fold**. Kết quả của tất
cả các fold ghép lại thành một chuỗi dự báo out-of-sample dài, bao phủ nhiều chế độ thị
trường (2022 lãi suất tăng, 2023 đi ngang, 2024–2026 vàng tăng mạnh).

Cách này trả lời câu hỏi mà một tập test duy nhất không trả lời được: *kết quả có phụ thuộc
vào một giai đoạn may mắn không?*

## 2. Expanding Window

Ở mỗi fold, dữ liệu huấn luyện **luôn bắt đầu tại cùng một mốc** (2020-01-01, sample đầu
tiên có nhãn là 2020-01-14) và kéo dài tới ngay trước fold test. Fold sau có history dài
hơn fold trước:

```text
fold_01  train 2020-01 ────────── 2021-12-31 | purge | test 2022-01 → 2022-02
fold_02  train 2020-01 ──────────────── 2022-04-30 | purge | test 2022-05 → 2022-06
...
fold_14  train 2020-01 ─────────────────────────────── 2026-04-30 | purge | test 2026-05 → 2026-06
```

Nhãn của một fold test trước sẽ trở thành dữ liệu train của các fold sau — hợp lệ, vì khi
fold sau bắt đầu, các nhãn đó đã thực sự quan sát được.

Lịch 14 fold (2 tháng mỗi fold) được **cố định trước** trong config. Fold nào dữ liệu
không đủ sẽ bị báo cáo "unavailable" — không bao giờ được thay bằng giai đoạn khác.

## 3. Expanding và Rolling window khác nhau thế nào

| | Expanding | Rolling |
|---|---|---|
| Điểm bắt đầu train | cố định | trượt theo thời gian |
| Kích thước train | tăng dần | cố định |
| Ưu điểm | dùng tối đa dữ liệu, ổn định | thích nghi nhanh với regime mới |
| Nhược điểm | dữ liệu cũ có thể lỗi thời | ít dữ liệu, phương sai cao |

Prompt #8 chỉ dùng expanding (config `type: expanding`, các kiểu khác bị từ chối).

## 4. Tại sao cần purge gap

Nhãn 4H của sample có prediction origin `t` là giá đóng cửa tại `t + 4h`. Nếu một sample
train có origin 2 giờ trước fold test, nhãn của nó được quan sát *bên trong* fold test →
rò rỉ thông tin.

Quy tắc (theo **giờ UTC thực**, không xoá máy móc 4 dòng):

- sample train cần `prediction_origin < test_start − 4h`, do đó mọi
  `target_time = origin + h < test_start` (h ≤ 4);
- quy tắc tương tự áp dụng trước internal validation;
- sau khi cắt, `assert_labels_before` kiểm tra lại trên dữ liệu: nhãn train cuối cùng phải
  nhỏ hơn hẳn ranh giới.

Vì dùng thời gian thực, nếu ranh giới rơi vào thứ Hai thì các nến thứ Sáu (cách hơn 48 giờ)
được giữ nguyên; nếu rơi vào ngày thường thì đúng 4 origin bị purge. Không có target giả qua
cuối tuần: sample không có nhãn (`target_available = False`) đơn giản là không được dùng.

## 5. Tại sao phải retrain từng fold

Dùng lại checkpoint đã train trên toàn bộ dữ liệu (Prompt #5/#6) để "giả lập" walk-forward
sẽ là rò rỉ: model đó đã thấy dữ liệu của các fold test. Vì vậy mỗi fold train **model mới**
chỉ với history được phép. Code tái sử dụng các class có sẵn (`XGBoostForecaster`,
`build_network`/`train_network`, `SequencePreprocessor`, `TargetScaler`) nhưng không tải bất
kỳ trọng số hay scaler production nào.

- **XGBoost Return**: fit trên toàn bộ history của fold (train + internal validation),
  giống `final_fit: train_validation` của Prompt #5; không early stopping vì
  `n_estimators` là một phần của cấu hình đã chọn.
- **GRU**: fit trên phần history trước internal validation; early stopping theo loss trên
  internal validation (6 tháng cuối của history, đã purge) — **không bao giờ** trên fold
  test. Scaler đặc trưng và scaler target fit trên phần train của fold.
- **Naive**: không học gì.

Context của cửa sổ chuỗi (sequence window) bị cắt tại cuối fold test, và cửa sổ chỉ chứa
các nến có open time ≤ T.

## 6. Tại sao hyperparameter phải cố định ở vòng đầu

Nếu chọn hyperparameter theo kết quả từng fold test, fold test trở thành tập tuning và
kết quả bị lạc quan. Vòng đầu chỉ kiểm tra **độ ổn định của cấu hình đã chọn**:

- XGBoost Return 1H/4H: hyperparameter trong `artifacts/models/xgboost/model_registry.json`;
- GRU 1H: seq 24, hidden 32, 2 layer; GRU 4H: seq 48, hidden 64, 2 layer; dropout 0.2,
  lr 0.001, batch 64, AdamW, patience 12 (từ `deep_learning_registry.json` và metadata
  checkpoint);
- một seed duy nhất (`project.random_seed = 42`), không chạy nhiều seed để chọn seed đẹp.

Tất cả được sao chép vào manifest (kèm SHA-256 của file nguồn) trước khi chạy.

## 7. Tại sao không dùng Test để tuning

Tập dùng để quyết định (chọn tham số, early stopping, chọn model) không còn là ước lượng
độc lập. Trong walk-forward: early stopping dùng internal validation; lựa chọn primary
candidate dùng kết quả validation có sẵn; fold test chỉ được dùng để đo.

## 8. Naive Baseline

`predicted_close = current_close` (dự báo "giá không đổi"). Với giá vàng H1 — gần như
random walk ở khung ngắn — đây là đối thủ rất khó thắng. Mọi model được so với Naive **trên
đúng cùng các prediction origin** (inner join, kiểm tra target time / giá hiện tại / giá thực
khớp nhau).

## 9. MAE Improvement

```
MAE_model = mean |actual_close − predicted_close|
MAE_naive = mean |actual_close − current_close|
improvement_pct = (MAE_naive − MAE_model) / MAE_naive × 100
```

Dương = tốt hơn Naive. Nếu `MAE_naive = 0` thì improvement **không xác định** (None),
không thay bằng số tuỳ ý. **Pooled MAE** được tính trên toàn bộ sample out-of-sample đã
align của các fold hợp lệ (trọng số theo số sample), không phải trung bình các MAE của fold.

## 10. Return Correlation

Tương quan Pearson (chính) và Spearman (phụ) giữa return dự báo và return thực tế
`h` giờ, cùng sample, không trộn 1H với 4H. Không tính khi < 30 sample hoặc phương sai bằng
0 (ví dụ Naive luôn dự báo return 0). Tương quan dương **không** đồng nghĩa với lợi nhuận:
nó bỏ qua chi phí giao dịch, spread, độ lớn sai số và quản lý vị thế.

## 11. Fold Win Rate

Một fold "thắng" khi `MAE_model < MAE_naive` (bằng nhau không tính là thắng).
`win_rate = số fold thắng / số fold hợp lệ`, so sánh **chính xác bằng phân số** (10/14 =
71,4 % đạt 70 %; 9/13 = 69,2 % không đạt — không làm tròn). Fold hợp lệ: unit hoàn thành và
có ≥ 100 sample đã align. Fold lỗi kỹ thuật được ghi lại với lý do, không bị bỏ qua và không
được coi là thắng.

## 12. Diebold–Mariano Test

So sánh độ chính xác *kỳ vọng* của hai chuỗi dự báo trên cùng sample:

```
d_t = |e_naive_t| − |e_model_t|            (dương = model chính xác hơn)
H0: E[d_t] ≤ 0     H1: E[d_t] > 0          (một phía, alpha = 0.05)
DM = mean(d) / sqrt(LRV / T)
```

p-value từ phân phối Student t với `T − 1` bậc tự do (p-value chuẩn cũng được báo cáo). Đây
**không phải** t-test độc lập: phương sai được ước lượng bằng HAC (mục 13).

Kiểm định tổng hợp (pooled) nối các sample của tất cả fold hợp lệ. DM từng fold chỉ là thống
kê mô tả, không dùng để chọn fold. Các trường hợp không hợp lệ trả về `valid = False` kèm lý
do: thiếu sample (< 100), hai dự báo trùng nhau, phương sai bằng 0.

## 13. HAC variance (Newey–West)

Sai số của các dự báo liên tiếp tương quan với nhau; với 4H, các cửa sổ dự báo chồng lấn
(sai số tối ưu là MA(h−1)). Bỏ qua điều này sẽ làm DM quá lớn (unit test cho thấy với một
chuỗi MA(3), bỏ qua phụ thuộc làm thống kê tăng ~2 lần).

```
LRV = γ0 + 2 Σ_{k=1..L} (1 − k/(L+1)) γk          (Bartlett, L = 24 quan sát, ≥ h − 1)
γk  = (1/T) Σ_fold Σ_{t, t+k cùng fold} (d_t − d̄)(d_{t+k} − d̄)
```

**Ranh giới fold**: tích chéo chỉ được tính giữa hai quan sát cùng một fold, nên khoảng 2
tháng giữa hai fold không bao giờ bị coi là các giờ liên tiếp. Quy tắc chọn lag (cố định
L = 24 ≈ một ngày giao dịch) được khoá trước khi chạy. Hệ số Harvey–Leybourne–Newbold
được báo cáo phụ (≈ 1 khi T hàng nghìn).

## 14. Statistical Significance

"Có ý nghĩa thống kê ở 5 %" nghĩa là: nếu model thật sự không tốt hơn Naive, xác suất thấy
lợi thế lớn như vậy (hoặc hơn) chỉ do ngẫu nhiên là < 5 %. Nó **không** nói lợi thế đủ lớn
để có giá trị kinh tế; một lợi thế 0,1 % MAE có thể có ý nghĩa thống kê với mẫu lớn mà vẫn vô
dụng trong thực tế.

## 15. Multiple Comparison

Thử nhiều model/horizon rồi báo cáo p-value nhỏ nhất làm tăng xác suất "phát hiện" giả.
Quy tắc đã đăng ký: **một kiểm định confirmatory duy nhất** (primary candidate, 4H). Các so
sánh còn lại (model kia ở 4H, cả hai ở 1H, LSTM nếu chạy) là exploratory; p-value điều chỉnh
Holm được báo cáo để tham khảo nhưng không bao giờ dùng cho quyết định.

## 16. Pre-Registered Decision Rules

Trước khi chạy, manifest (`experiments/<id>/manifest.json`) khoá: lịch fold, phiên bản dữ
liệu, hyperparameter, seed, metric, đặc tả DM, quy tắc quyết định, primary candidate. Hash
SHA-256 của nội dung được lưu; lần chạy sau (resume, report) phải có cùng hash, nếu không sẽ
bị từ chối — muốn đổi phương pháp phải tạo `--experiment-id` mới và ghi rõ là nghiên cứu bổ
sung.

**Primary candidate** = model 4H có validation MAE thấp hơn giữa XGBoost Return và GRU trên
tập validation chung của Prompt #6: GRU 4H (10,386 so với 10,430 USD). Nếu không có kết quả
validation hợp lệ → mặc định XGBoost Return 4H.

**PASS** khi primary candidate đồng thời:

1. thắng Naive ở ≥ 70 % fold hợp lệ;
2. DM một phía, pooled, p < 0,05;
3. pooled MAE improvement > 0.

**FAIL** khi có điều kiện không đạt. **INCONCLUSIVE** khi < 10 fold hợp lệ, có fold lỗi kỹ
thuật, thí nghiệm chưa chạy xong, DM không hợp lệ hoặc improvement không xác định. Kết quả 1H
được báo cáo nhưng không thay thế điều kiện 4H.

## 17. Model Optimization Gate

`scripts/08_optimize_models.py` chỉ chạy khi `decision.json` là PASS, thuộc đúng manifest
đã khoá (hash khớp, manifest không bị sửa) và trạng thái thí nghiệm là `completed`.
FAIL/INCONCLUSIVE → từ chối, in lý do, exit code 2. Không có cờ ghi đè, không dùng
`--retrain-after-test`.

Khi cổng mở, kế hoạch tối ưu giới hạn ở giai đoạn phát triển (origin và target trước
`evaluation_end` / holdout), tối đa 12 trial mỗi model, chỉ ghi vào
`experiments/optimization_v1/`. Phần tìm kiếm chỉ được xây dựng **sau khi** đã có PASS
thực sự (hiện `run_optimization` cố ý báo `NotImplementedError`).

## 18. Final Holdout

Cần phân biệt: fold test của walk-forward, internal validation trong fold, và final holdout
chưa từng được chạm tới.

Trong dự án này **không có untouched final holdout**: test split của Prompt #4
(2025-10-27 → 2026-11-13) đã được đánh giá ở Prompt #5 và #6 (có
`test_evaluation_record.json`). Giai đoạn từ 2026-07-01 nằm trong test split đó nên được
manifest ghi `already_used`, không được gọi là holdout độc lập và không tham gia walk-forward
(`evaluation_end = 2026-07-01`, exclusive).

Ngoài ra, manifest ghi lại việc dùng trước của từng fold:

- fold 01–09 nằm trong train split của Prompt #5 (CV tuning XGBoost);
- fold 09–12 chồng lên validation 2024-10 → 2025-10 dùng để chọn cấu hình;
- fold 12–14 nằm trong test split đã báo cáo.

→ walk-forward ở đây là **nghiên cứu out-of-sample lịch sử** của các cấu hình đã chọn, có
selection bias (thuận lợi cho model) ở các fold đầu. Đánh giá độc lập thực sự chỉ có thể làm
**prospectively** trên dữ liệu mới sau 2026-11-13.

## 19. Artifact Isolation

- Mọi file ghi ra nằm dưới `artifacts/walk_forward/` (`ExperimentPaths.guard` từ chối đường
  dẫn khác); output root không được trùng với đường dẫn được bảo vệ.
- Trước và sau mỗi lần chạy, SHA-256 của các đường dẫn được bảo vệ (`protected_paths`:
  `artifacts/models/`, test records, prediction cũ, `configs/dashboard.yaml`, `data/raw`,
  `data/interim`, `data/processed`) được so sánh; khác biệt → lỗi
  `ProtectedArtifactChangedError`. Snapshot lưu tại `experiments/<id>/integrity/`.
- Không cập nhật registry production, không đổi model của Dashboard, không deploy checkpoint
  nào. Model của fold chỉ dùng cho nghiên cứu.

Cấu trúc:

```text
artifacts/walk_forward/
├── experiments/wf_v1/
│   ├── manifest.json, manifest.sha256, state.json, decision.json
│   ├── integrity/               protected_before_*.json, protected_after_*.json
│   ├── folds/fold_XX/           models/, scalers/, predictions/, histories/, status.json
│   ├── summary/                 fold_metrics, summary, common_sample_summary, by_year,
│   │                            by_regime, leave_one_fold_out, runtime, oos_aligned_predictions
│   └── statistics/              diebold_mariano.json, dm_by_fold.csv
├── figures/wf_v1/               01_timeline.png … 10_summary.png
└── reports/wf_v1_report.md
```

## 20. Computational Cost

Đo thực tế trên RTX 3060 Laptop (6 GB), XGBoost trên CPU: XGBoost ~2 s mỗi model, GRU
khoảng 20–90 s mỗi model tuỳ độ dài history và số epoch trước early stopping. Thời gian từng
unit/fold/tổng được ghi trong `state.json` và `summary/runtime.csv`. GRU chạy tuần tự (không
chạy song song để tránh thiếu VRAM); lỗi OOM được ghi là `cuda_out_of_memory`.

**Resume**: mỗi unit (fold × model × horizon) có trạng thái riêng. `--resume` bỏ qua unit đã
hoàn thành dưới cùng manifest hash (file prediction tồn tại, hash khớp), chạy lại unit lỗi,
và không dùng cache từ cấu hình khác. Bị ngắt giữa chừng → `state.json` ghi `interrupted`.

Lệnh (PowerShell, từ thư mục gốc dự án, venv đã kích hoạt, cần `pip install -e ".[dl]"`
với bản torch CUDA để dùng GPU):

```powershell
python scripts/07_walk_forward.py --check-only    # kiểm tra dữ liệu, fold, cấu hình, isolation
python scripts/07_walk_forward.py --dry-run       # in toàn bộ kế hoạch, không train
python scripts/07_walk_forward.py --run           # khoá manifest và chạy
python scripts/07_walk_forward.py --resume        # tiếp tục nếu bị ngắt
python scripts/07_walk_forward.py --report-only   # tạo lại bảng/biểu đồ/báo cáo
python scripts/08_optimize_models.py              # chỉ chạy nếu decision = PASS
```

Tuỳ chọn: `--experiment-id`, `--models naive,xgboost_return,gru`, `--horizons 1,4`,
`--device auto|cuda|cpu`, `--skip-plots`. Đổi models/horizons làm đổi manifest → cần
experiment id mới.

## 21. Limitations

- Một broker (MetaQuotes-Demo); dữ liệu tick/giá khác giữa các broker; lịch giao dịch đổi
  vào 04/2026.
- Regime thị trường thay đổi; kết quả lịch sử không bảo đảm cho tương lai.
- Sai số 4H chồng lấn → phụ thuộc chuỗi mạnh; HAC chỉ là xấp xỉ, kích thước kiểm định DM có
  thể lệch khi phụ thuộc mạnh hoặc mẫu nhỏ.
- Các fold dùng chung history (expanding) nên không độc lập; 14 fold không phải 14 phép thử
  độc lập.
- Selection bias: cấu hình cố định đã được chọn với dữ liệu chồng lên các fold đầu.
- Không có untouched final holdout (mục 18).
- MAE thấp không bảo đảm lợi nhuận giao dịch; dự án không tạo tín hiệu BUY/SELL.

Kết quả cụ thể của lần chạy `wf_v1`: xem `artifacts/walk_forward/reports/wf_v1_report.md`
và mục "Kết quả wf_v1" bên dưới.

---

## Kết quả wf_v1 (chạy 2026-11-16)

Manifest khoá trước khi train (`b08250f7…`), 14/14 fold hợp lệ cho mọi model, 84 unit
hoàn thành, 0 lỗi; 14,5 phút trên RTX 3060 Laptop (GRU ~28 s/model, XGBoost ~3 s/model).
81 file được bảo vệ giống hệt trước/sau khi chạy.

| Model | Vai trò | Win rate | Pooled MAE | Pooled naive MAE | Improvement | Return corr | DM stat | DM p (1 phía) |
|---|---|---|---|---|---|---|---|---|
| GRU 4H | **primary** | 3/14 (21 %) | 9,333 | 9,269 | −0,69 % | −0,014 | −4,85 | > 0,999 |
| XGBoost Return 4H | phụ | 3/14 (21 %) | 9,518 | 9,311 | −2,22 % | +0,025 | −3,69 | > 0,999 |
| GRU 1H | phụ | 5/14 (36 %) | 4,430 | 4,424 | −0,14 % | −0,007 | −4,02 | > 0,999 |
| XGBoost Return 1H | phụ | 3/14 (21 %) | 4,463 | 4,422 | −0,93 % | −0,031 | −3,56 | > 0,999 |

**Quyết định: FAIL** (cả ba điều kiện đều không đạt). Không model nào dương ở bất kỳ năm nào
(2022–2026); bỏ lần lượt từng fold không làm đổi dấu kết quả; không regime biến động nào cho
lợi thế. Thống kê DM âm cho thấy (mô tả, không phải kiểm định đã đăng ký) Naive *chính xác
hơn* các model. GRU 4H dừng sớm ở epoch 1 trong 13/14 fold: mạng gần như giữ nguyên trạng
thái khởi tạo (dự báo return ≈ 0 ≈ Naive) và phần lệch nhỏ khỏi 0 chỉ làm sai số tăng.

Theo quy tắc đã đăng ký: không chạy optimization (`08_optimize_models.py` từ chối), không đổi
tiêu chí. Chi tiết: `artifacts/walk_forward/reports/wf_v1_report.md`.
