# Deep Learning: LSTM & GRU – dự đoán Close XAUUSD H1 tại T+1H và T+4H

Tài liệu cho bước 05 (train) và 06 (đánh giá). Code: `src/gold_forecast/models/deep_learning/`, `src/gold_forecast/evaluation/compare_dl.py`; script `scripts/05_train_dl.py`, `scripts/06_evaluate_dl.py`; notebook `notebooks/04_deep_learning.ipynb`; cấu hình `configs/deep_learning.yaml`.

> Số liệu ở mục 16–17 lấy từ lần chạy thực tế ngày 2026-11-13 (mục 16). Chạy lại pipeline thì đọc số mới trong `artifacts/metrics/deep_learning/`.

## 1. Deep Learning cho dự báo chuỗi thời gian

XGBoost (Prompt #5) nhìn mỗi mẫu như **một hàng** feature đã được "làm phẳng" (lag, rolling, chỉ báo). Mạng hồi quy (RNN) nhìn mỗi mẫu như **một chuỗi** các nến theo thứ tự thời gian và tự học cách tóm tắt chuỗi đó. Đây là bài toán **multivariate time-series forecasting**: input là tensor `[batch_size, sequence_length, num_features]`, output là một số.

| Ký hiệu | Ý nghĩa | Giá trị thực tế |
|---|---|---|
| `batch_size` | số mẫu mỗi lần cập nhật | 64 (mặc định) |
| `sequence_length` (L) | số **nến** (không phải số giờ) trong cửa sổ | 24 / 48 / 72 |
| `num_features` | số cột input mỗi nến | 100 = 80 feature `scale_free` + 20 cột chỉ báo missing (lấy từ schema, không hardcode) |

Mỗi horizon (1H, 4H) và mỗi loại mạng có một model riêng, tổng cộng 4 model: `lstm_1h`, `gru_1h`, `lstm_4h`, `gru_4h`.

## 2. Sequence Dataset – `models/deep_learning/dataset.py`

### 2.1. Căn chỉnh thời gian

```text
time T              = giờ mở của nến cuối trong cửa sổ (nến vừa đóng)
prediction_origin   = T + 1h
cửa sổ              = L hàng (nến) liên tiếp kết thúc tại T: T-(L-1) ... T
target              = target_return_<h>h(T) lấy từ file split của Prompt #4
```

Mọi nến trong cửa sổ có giờ mở ≤ T nên đã đóng tại `prediction_origin`; cửa sổ không bao giờ chứa nến sau T. Có test cho trường hợp lệch một nến (off-by-one) và test look-ahead: cắt dữ liệu tại T, dựng cửa sổ, thêm dữ liệu sau T, dựng lại → cửa sổ tại T giống hệt.

Target dùng nguyên định nghĩa Prompt #4: căn theo giờ đồng hồ UTC, mẫu 4H chỉ có nhãn khi đủ các nến `t+1h … t+4h` (`use_<h>h`), không dùng `shift(-h)`.

### 2.2. Nến thiếu và chính sách gap

Kiểm tra thực tế trên dữ liệu: **đoạn H1 liên tục dài nhất chỉ có 23 nến**, vì XAUUSD nghỉ khoảng 1 giờ mỗi ngày (1.230 lần nghỉ giữa phiên, 301 lần nghỉ cuối tuần, 249 gap chưa phân loại trong 40.438 nến). Chính sách "chỉ tạo sequence trong đoạn liên tục tuyệt đối" sẽ cho **0 mẫu** với L = 24/48/72. Chính sách áp dụng (`sequence.allowed_gap_categories`):

- Cửa sổ **được** đi qua các lần đóng cửa **đã biết, theo lịch** (`daily_break`, `weekend` theo `quality.GapRules`).
- Cửa sổ đi qua **gap chưa phân loại** (thiếu nến trong giờ giao dịch, ngày lễ, lỗ dữ liệu) **bị loại**.
- Cửa sổ có một nến thiếu feature bắt buộc (giai đoạn warm-up) bị loại.
- Không tạo nến, không forward-fill. Số mẫu bị loại được đếm theo lý do (`dropped_by_reason` trong metadata checkpoint và `--check-only`).
- 24 nến **không** được coi là 24 giờ: feature `elapsed_hours_lag_1` (có trong input) cho mạng biết khoảng cách thời gian thật tới nến trước, nên mạng "thấy" từng lần nghỉ. Thời gian thực mà cửa sổ bao phủ được báo cáo (`window_span_hours`: L=48 → trung vị 50 giờ; L=72 → 123 giờ vì thường đi qua cuối tuần).

Phát hiện khi làm bước này: **từ tháng 4/2026 broker đổi lịch** – nghỉ giữa phiên 16:00–18:00 New York (trước đó 17:00–18:00) và đóng cửa thứ Sáu lúc 16:00 (trước đó 17:00). Với cấu hình cũ, mọi lần nghỉ trong năm 2026 bị coi là "chưa phân loại" (165 gap so với 11–14 các năm trước) và gần như toàn bộ cửa sổ năm 2026 bị loại. `configs/base.yaml` (`quality.daily_break_hours: [16, 17]`, `weekly_close_hour: 16`) đã được cập nhật để bao cả hai lịch; sau đó 2026 còn 12 gap chưa phân loại và 87–92% cửa sổ L=48 hợp lệ ở mọi năm (2020–2026). Thay đổi này chỉ ảnh hưởng *phân loại* gap (báo cáo, chính sách cửa sổ, kiểm tra lịch khi inference), không thay đổi giá trị dữ liệu, target hay split. Báo cáo gap của bước 02 sẽ cập nhật khi chạy lại `02_eda` / `02_build_dataset`.

### 2.3. Gán split

Mẫu lấy từ chính các file split của Prompt #4 (cùng ranh giới, cùng purge 4 giờ, cùng `use_<h>h`), nên một mẫu thuộc split nào được quyết định bởi `prediction_origin` và target giống hệt XGBoost. Lịch sử của cửa sổ lấy từ file feature đầy đủ: mẫu Validation có thể dùng nến của giai đoạn Train làm ngữ cảnh (đã tồn tại tại thời điểm dự đoán); target của mẫu Train cuối cùng vẫn kết thúc trước mẫu Validation đầu tiên (có test). Khi train, ngữ cảnh bị **cắt tại nến Validation cuối cùng** – không nến nào của giai đoạn Test vào dataset train/validation, và `05_train_dl.py` không mở file test.

### 2.4. `GoldSequenceDataset`

Ma trận ngữ cảnh đã scale `[số nến, 100]` + vị trí nến cuối của mỗi mẫu. `dataset[i]` → cửa sổ `[L, 100]` và target; `dataset[mảng chỉ số]` → cả batch `[B, L, 100]` bằng một phép lấy chỉ số vector hóa (dùng với `BatchSampler`, `batch_size=None`), không sao chép toàn bộ cửa sổ vào bộ nhớ. Đây là một `torch` Dataset theo giao thức (`__len__`/`__getitem__`), nên module không cần import torch.

## 3. Chuẩn hóa

| Thành phần | Cách làm | Lý do |
|---|---|---|
| Feature | `(x − mean_train) / std_train` (`TrainOnlyScaler`, từ chối mọi hàng không phải Train) | Validation/Test chỉ transform |
| Feature nullable | NaN → 0 sau khi scale (= trung bình Train) **và** cột `<feature>__missing` = 1 | NaN có nghĩa (return qua gap), không âm thầm thay bằng 0 |
| Feature mức giá USD | **Không dùng** (feature set `scale_free`) | Giá 2020–2024 là 1.450–2.690 USD; Validation 2.540–4.380, Test 3.870–5.560: z-score của giá tuyệt đối sẽ nằm ngoài miền đã học (cùng lỗi ngoại suy làm hỏng XGBoost Direct) |
| Target | return / std_train, **không trừ trung bình** | Đầu ra 0 = "không đổi" = Naive; inverse chính xác trước khi đánh giá bằng USD |

Scaler và danh sách cột (đúng thứ tự) được lưu trong metadata của checkpoint và dùng lại khi đánh giá/inference.

## 4. LSTM là gì – `GoldLSTM` (`lstm.py`)

```text
[batch, L, 100] → nn.LSTM(hidden 64, 2 lớp, dropout 0.2, batch_first) → h_L (lớp trên cùng)
                → Dropout(0.2) → Linear(64 → 1) → return dự đoán (đã scale)
```

Tại mỗi nến, LSTM cập nhật hai trạng thái:

- **Cell state** `c_t` – bộ nhớ dài hạn: `c_t = f_t ⊙ c_{t−1} + i_t ⊙ g_t`. Forget gate `f_t` quyết định giữ bao nhiêu bộ nhớ cũ, input gate `i_t` quyết định ghi bao nhiêu thông tin mới `g_t`. Cập nhật kiểu cộng giúp gradient đi qua nhiều bước mà không tắt dần.
- **Hidden state** `h_t = o_t ⊙ tanh(c_t)` – phần lớp "công bố" ra ngoài, qua output gate `o_t`.

Lớp thứ hai đọc chuỗi hidden state của lớp thứ nhất. Dự báo dùng `h_L` của lớp trên cùng (bản tóm tắt sau khi đọc nến T) → **Fully Connected Head** (một `Linear`, không activation giới hạn đầu ra) → **forecast output**. Trọng số của lớp output khởi tạo rất nhỏ nên mạng chưa train dự đoán ≈ 0, tức bắt đầu từ Naive và phải học để vượt nó. Mặc định một chiều; một LSTM hai chiều đọc cửa sổ theo cả hai hướng cũng **không** gây rò rỉ tương lai, vì toàn bộ cửa sổ chỉ chứa nến ≤ T – nhưng chưa có bằng chứng cần đến nên không bật.

Số tham số thực tế (100 input, hidden 64, 2 lớp): **75.841**.

## 5. GRU là gì – `GoldGRU` (`gru.py`)

GRU chỉ có **một** trạng thái `h_t`:

- **Update gate** `z_t` – giữ bao nhiêu trạng thái cũ, thay bao nhiêu bằng trạng thái ứng viên;
- **Reset gate** `r_t` – trạng thái cũ góp bao nhiêu vào trạng thái ứng viên.

Kiến trúc, head, dữ liệu và quy trình đánh giá giống hệt LSTM để so sánh công bằng. Số tham số: **56.897**.

## 6. LSTM khác GRU thế nào

| | LSTM | GRU |
|---|---|---|
| Trạng thái | cell state + hidden state | một hidden state |
| Khối cổng | 4 (input, forget, cell, output) | 3 (update, reset, candidate) |
| Tham số hồi quy cùng hidden size | 4·(in·h + h² + 2h) | 3·(in·h + h² + 2h) → ít hơn 25% |
| Lý thuyết | bộ nhớ dài hạn tách riêng | đơn giản hơn, thường train nhanh hơn |

"GRU nhanh hơn / tốt hơn" không được giả định: mục 16 đo thực tế trên máy này.

## 7. Các hyperparameter

- **Sequence length**: bao nhiêu nến quá khứ mạng được đọc. Dài hơn = nhiều ngữ cảnh hơn nhưng nhiều cửa sổ bị loại hơn (dễ chạm gap chưa phân loại) và train chậm hơn.
- **Hidden size**: kích thước trạng thái – dung lượng của mạng.
- **Number of layers**: số lớp hồi quy xếp chồng.
- **Dropout**: tắt ngẫu nhiên một phần neuron khi train (giữa các lớp và trước head) để giảm overfitting; tắt khi đánh giá.
- **Loss**: MSE trên target đã scale (có thể chọn Huber). Loss chỉ để tối ưu; kết quả báo cáo luôn là MAE/RMSE của giá Close (USD).
- **Optimizer**: AdamW (lr 0.001, weight decay 1e-4 – weight decay tách khỏi gradient).
- **Early stopping**: theo dõi validation loss sau mỗi epoch; không cải thiện trong 12 epoch thì dừng và **khôi phục trọng số của epoch tốt nhất**. Không bao giờ dùng Test.
- **Learning rate scheduler**: `ReduceLROnPlateau` – validation loss không giảm 4 epoch thì nhân learning rate với 0.5 (tối thiểu 1e-5).
- **Gradient clipping**: `clip_grad_norm_(max_norm=1.0)` giới hạn độ lớn gradient, chống exploding gradient – vấn đề kinh điển của RNN. Norm trước khi clip và tỷ lệ batch bị clip được ghi trong history.

## 8. Trainer – `trainer.py`

Mỗi epoch: (1) `model.train()`, các batch cửa sổ Train theo thứ tự ngẫu nhiên có seed (chỉ xáo trộn *thứ tự batch* trong Train, không trộn split hay thời gian), backward, clip, step; (2) `model.eval()` + `torch.no_grad()` tính validation loss (không cập nhật tham số – có test); (3) scheduler và early stopping. History (`train_loss`, `monitor_loss`, learning rate, gradient norm, thời gian/epoch) được lưu cho mọi trial.

**Reproducibility**: seed 42 (từ `base.yaml`) cho Python, NumPy, PyTorch, CUDA trước mỗi trial; `cudnn.deterministic = True`, `benchmark = False`. Hai lần chạy cùng cấu hình trên cùng GPU cho kết quả giống hệt (đã kiểm tra); CPU và GPU cho kết quả khác nhau rất nhỏ – không khẳng định giống nhau trên mọi phần cứng.

**Device**: `device: auto` chọn CUDA nếu có, rồi MPS, rồi CPU; không crash khi không có GPU. Máy chạy thực tế: NVIDIA RTX 3060 Laptop (6 GB), PyTorch 2.11 + CUDA 12.8, khoảng 4 giây/epoch (CPU 16 luồng: khoảng 24 giây/epoch). `num_workers = 0` (dữ liệu nằm sẵn trong RAM; worker chỉ thêm chi phí trên Windows), `pin_memory` khi dùng CUDA, không dùng AMP.

## 9. Hyperparameter tuning – `tuning.py`

Không chạy toàn bộ tổ hợp. Tối đa `tuning.max_trials` (= 8) lần train cho mỗi (model, horizon), mỗi giai đoạn giữ cấu hình tốt nhất đến lúc đó:

1. `default` – cấu hình trong YAML;
2. `sequence_length` – L = 24, 72 (48 đã có);
3. `architecture` – hidden {32, 64, 128} × layers {1, 2};
4. `regularization` (khi tăng `max_trials` lên 12) – dropout {0.0, 0.3}, lr 0.0005, batch 32, từng tham số một.

**Điểm của một trial = MAE (USD) / MAE của Naive trên cùng mẫu.** Lý do: mỗi L giữ một tập mẫu khác nhau (cửa sổ dài hay chạm gap hơn), nên MAE thô của hai L không so được; trong cùng một L tỷ lệ này xếp hạng giống hệt MAE. (Lần chạy đầu tiên dùng MAE thô đã được dừng và chạy lại khi phát hiện vấn đề này.) Mọi trial và history được lưu (`artifacts/metrics/deep_learning/trials.csv`, `histories/`).

## 10. Data leakage – các biện pháp

| Nguồn rò rỉ | Biện pháp |
|---|---|
| Cửa sổ chứa nến sau T | Cửa sổ kết thúc đúng tại T; test off-by-one và test look-ahead (thêm dữ liệu sau T không đổi cửa sổ) |
| Target/metadata trong input | Input lấy theo tên từ schema; test |
| Nhãn chồng lấn qua ranh giới | Dùng split + purge của Prompt #4; test target Train < origin Validation |
| Scaler nhìn thấy Validation/Test | `TrainOnlyScaler` từ chối hàng không phải Train; test |
| Test vào train/tuning | `05_train_dl.py` không mở file test, ngữ cảnh cắt tại nến Validation cuối; test chạy train khi đã xóa `test.parquet` |
| Early stopping/scheduler dùng Test | Chỉ dùng validation (hoặc đuôi Train đã purge) |
| Tune lại sau khi xem Test | `test_evaluation_record.json` khóa `05_train_dl.py` (trừ `--retrain-after-test`, có ghi lịch sử) |

**Hạn chế có chủ đích**: theo yêu cầu, early stopping theo dõi **validation loss**, và Validation cũng dùng để chọn cấu hình → MAE Validation của model được chọn bị **lạc quan**. Tập Test (đánh giá một lần) là ước lượng độc lập. Có thể đổi sang `early_stopping.monitor: train_tail` (15% cuối của Train, đã purge theo horizon) để Validation chỉ dùng cho việc chọn model.

## 11. Checkpoint – `checkpoints.py`

```text
artifacts/models/lstm/lstm_1h_best.pt   + lstm_1h_best.meta.json
artifacts/models/lstm/lstm_4h_best.pt   + ...
artifacts/models/gru/gru_1h_best.pt     + ...
artifacts/models/gru/gru_4h_best.pt     + ...
artifacts/models/deep_learning_registry.json
```

`.pt` chỉ chứa `state_dict` (tensor) và được load bằng `torch.load(..., weights_only=True)` – không unpickle đối tượng Python tùy ý. Sidecar `.meta.json` chứa: loại model, horizon, sequence length, input size, tên và thứ tự cột input, hyperparameter, target type, scaler (feature + target), version/fingerprint schema, fingerprint dataset, thời điểm train (UTC), best epoch, best validation loss, metrics Validation, PyTorch version, seed, thiết lập determinism, device, SHA-256 của file trọng số. Không chứa thông tin đăng nhập MT5. Khi load: kiểm tra hash, fingerprint schema, khớp `input_size` với số cột của scaler, và `load_state_dict(strict=True)`. `06_evaluate_dl.py` load lại checkpoint và kiểm tra dự đoán Validation trùng với dự đoán lúc train.

## 12. Đánh giá và so sánh công bằng – `evaluation/compare_dl.py`

- Mọi chỉ số tính trên **giá Close (USD)** sau khi inverse scale và quy đổi `close = current_close × (1 + return)`; tái sử dụng `evaluation/metrics.py` của Prompt #5 (MAE, RMSE, MAPE, Directional Accuracy với quy tắc change = 0, precision/recall tăng/giảm, improvement vs Naive).
- LSTM/GRU mất một số mẫu (cần L nến hợp lệ), và hai L khác nhau giữ hai tập mẫu khác nhau. Vì vậy với mỗi horizon: lấy **giao** các `prediction_origin` của mọi model, kiểm tra mọi model cùng `target_time`, `current_close`, `actual_close` (cùng nguồn), rồi **tính lại** Naive và XGBoost trên đúng các mẫu đó. Dự đoán XGBoost đọc từ file của bước 03/04 (Validation: model fit trên Train; Test: model refit Train+Validation như đã chọn ở Prompt #5) – không train lại, không tune bằng Test.
- Lựa chọn model mỗi horizon: MAE Validation thấp nhất trên mẫu chung, trong số Naive, XGBoost Direct/Return, LSTM, GRU.
- Bảng phụ `*_own_samples.csv`: LSTM/GRU trên toàn bộ mẫu của chính chúng, kèm MAE Naive trên cùng mẫu.
- Ngưỡng volatility regime: tam phân vị `atr_14_pct` tính trên **Train** (giống Prompt #5).

## 13. Biểu đồ

`python scripts/06_evaluate_dl.py [--test]` → `artifacts/figures/deep_learning/<split>/`:

| File | Nội dung |
|---|---|
| `01_lstm_learning_curves.png`, `02_gru_learning_curves.png` | Training vs validation loss, epoch tốt nhất |
| `03/04_actual_vs_predicted_{1h,4h}.png` | Close thực tế vs dự đoán (400 mẫu gần nhất; XGBoost Direct bỏ khỏi biểu đồ đè lớp vì sai số hàng trăm USD) |
| `05_lstm_vs_gru_mae.png` | MAE Naive / LSTM / GRU |
| `06_model_mae_comparison.png`, `06b_model_rmse_comparison.png` | Mọi model (mẫu chung) |
| `07_error_distribution.png`, `08_residuals_over_time.png` | Phân phối và chuỗi thời gian của sai số |
| `09_directional_accuracy.png` | Naive hiển thị N/A |
| `10_error_by_volatility_regime.png` | MAE theo nhóm biến động (ngưỡng từ Train) |
| `11_training_time.png` | Giây/epoch và tổng thời gian train |
| `12_sequence_length_comparison.png` | Cải thiện so với Naive theo L (cùng kiến trúc) |

## 14. Inference – `inference.py`

```powershell
python scripts/06_evaluate_dl.py --latest
```

Load checkpoint + scaler, kiểm tra schema, đọc `xauusd_h1_inference_ready.parquet`, dựng cửa sổ L nến kết thúc tại nến mới nhất và kiểm tra bằng đúng quy tắc lúc train. Cửa sổ không hợp lệ → `status = invalid_sequence`, không đưa ra con số. Cửa sổ dự báo rơi vào lần đóng cửa đã biết → `market_closed_in_horizon`. Dữ liệu cũ (không kết nối MT5) → `target_time_passed` (dự báo lịch sử, không phải thời gian thực). Output: `artifacts/predictions/deep_learning/latest_forecast.json` (model, horizon, `prediction_origin`, `target_time`, `current_close`, `predicted_return`, `predicted_close`, status, model nào được chọn trên Validation). Không tạo tín hiệu BUY/SELL.

## 15. Vì sao Deep Learning có thể không tốt hơn XGBoost (hay Naive)

- **Tín hiệu yếu**: return H1 của vàng gần như không tự tương quan; Prompt #5 cho thấy 130 feature kỹ thuật không giúp XGBoost vượt Naive. Một mô hình linh hoạt hơn không tạo ra tín hiệu không tồn tại – nó chỉ có thêm cách để khớp nhiễu.
- **Dữ liệu nhỏ so với số tham số**: ~24.000 cửa sổ Train cho ~56.000–76.000 tham số; nhiễu chiếm phần lớn phương sai target.
- **Thay đổi chế độ thị trường**: biến động và mức giá ở Validation/Test khác xa Train.
- **Feature đã được làm phẳng**: lag/rolling/chỉ báo đã mã hóa phần lớn thông tin thứ tự mà RNN có thể học.
- **Nhạy với hyperparameter và seed**, khó tái lập tuyệt đối giữa các phần cứng.

## 16. Kết quả thực tế (chạy ngày 2026-11-13)

Dữ liệu: cùng dataset với Prompt #5 (MetaQuotes-Demo, schema v1 `401cc5b32489859d`, dataset `a980080725086c11`). Train: origin 2020-01-14 → 2024-10-17; Validation: 2024-10-17 → 2025-10-27; Test: 2025-10-27 → 2026-11-13. GPU NVIDIA RTX 3060 Laptop, PyTorch 2.11.0 + CUDA 12.8, seed 42, cuDNN deterministic. Lệnh: `python scripts/05_train_dl.py --tune` (32 lần train, tổng 1.563 giây ≈ 26 phút), `python scripts/06_evaluate_dl.py`, rồi `--test` một lần.

### 16.1. Số cửa sổ hợp lệ (Train / Validation)

| Horizon | L = 24 | L = 48 | L = 72 |
|---|---|---|---|
| 1H | 25.452 / 5.459 | 24.302 / 5.189 | 23.153 / 4.936 |
| 4H | 21.959 / 4.706 | 20.961 / 4.470 | 19.967 / 4.252 |

Trên 26.922 mẫu Train có nhãn 1H, cửa sổ L=48 bị loại 2.575 lần vì đi qua gap chưa phân loại và 45 lần vì thiếu feature bắt buộc. Thời gian thực mà cửa sổ bao phủ (trung vị): 25 giờ (L=24), 50 giờ (L=48), 123 giờ (L=72).

### 16.2. Tuning (validation, MAE / MAE Naive trên cùng mẫu)

| Model | Cấu hình được chọn | Trial | Epoch chạy / tốt nhất | MAE / Naive (Validation) |
|---|---|---|---|---|
| `lstm_1h` | L 24, hidden 128, 1 lớp (117.889 tham số) | 6 / 8 | 13 / 1 | 0,99958 |
| `gru_1h` | L 24, hidden 32, 2 lớp (19.233 tham số) | 4 / 8 | 13 / 1 | 0,99940 |
| `lstm_4h` | L 48, hidden 64, 2 lớp (mặc định, 75.841) | 0 / 8 | 13 / 1 | 0,99812 |
| `gru_4h` | L 48, hidden 64, 2 lớp (mặc định, 56.897) | 0 / 8 | 13 / 1 | 0,99741 |

Ở **27/32 trial, epoch tốt nhất là epoch 1**; validation loss tăng ngay sau đó, và early stopping dừng ở epoch 13–16.

Sequence length (cùng kiến trúc mặc định; cải thiện so với Naive trên mẫu của chính mỗi L):

| | L = 24 | L = 48 | L = 72 |
|---|---|---|---|
| LSTM 1H | −0,04% | −0,07% | −0,05% |
| GRU 1H | −0,00% | −0,28% | −0,01% |
| LSTM 4H | −0,06% | +0,19% | −0,49% |
| GRU 4H | +0,02% | +0,26% | −0,08% |

### 16.3. Validation – mẫu chung (dùng để chọn model)

| Model | Horizon | n | MAE (USD) | RMSE (USD) | Directional Accuracy | Improvement vs Naive |
|---|---|---|---|---|---|---|
| Naive | 1H | 5.459 | 4,935 | 7,470 | N/A | 0% |
| XGBoost Direct | 1H | 5.459 | 501,272 | 643,038 | 48,29% | −10.058% |
| XGBoost Return | 1H | 5.459 | 4,948 | 7,509 | 50,12% | −0,28% |
| LSTM | 1H | 5.459 | 4,932 | 7,470 | 50,80% | +0,04% |
| **GRU** | 1H | 5.459 | **4,932** | 7,468 | 51,55% | **+0,06%** |
| Naive | 4H | 4.470 | 10,413 | 15,307 | N/A | 0% |
| XGBoost Direct | 4H | 4.470 | 512,725 | 652,567 | 46,15% | −4.824% |
| XGBoost Return | 4H | 4.470 | 10,430 | 15,288 | 52,15% | −0,16% |
| LSTM | 4H | 4.470 | 10,393 | 15,271 | 51,86% | +0,19% |
| **GRU** | 4H | 4.470 | **10,386** | 15,280 | 52,48% | **+0,26%** |

**Lựa chọn (MAE Validation, mẫu chung): `gru_1h` và `gru_4h`.** XGBoost mất 307 mẫu (1H) và 495 mẫu (4H) so với số mẫu của chính nó để về tập chung; số liệu XGBoost ở đây vì vậy khác nhẹ so với Prompt #5. Checkpoint load lại tái tạo dự đoán Validation với chênh lệch tối đa 0,00 USD.

### 16.4. Final Test – mẫu chung (chạy một lần lúc 2026-11-13T17:11:13Z, sau khi đã chọn)

| Model | Horizon | n | MAE (USD) | RMSE (USD) | Directional Accuracy | Improvement vs Naive |
|---|---|---|---|---|---|---|
| **Naive** | 1H | 5.462 | **10,480** | 16,556 | N/A | 0% |
| XGBoost Direct | 1H | 5.462 | 268,992 | 395,545 | 49,86% | −2.467% |
| XGBoost Return | 1H | 5.462 | 10,562 | 16,793 | 51,03% | −0,78% |
| LSTM | 1H | 5.462 | 10,489 | 16,559 | 50,32% | −0,09% |
| GRU (đã chọn) | 1H | 5.462 | 10,482 | 16,556 | 50,08% | −0,01% |
| **Naive** | 4H | 4.449 | **21,430** | 32,225 | N/A | 0% |
| XGBoost Direct | 4H | 4.449 | 255,170 | 373,202 | 49,76% | −1.091% |
| XGBoost Return | 4H | 4.449 | 21,801 | 32,631 | 51,22% | −1,73% |
| LSTM | 4H | 4.449 | 21,433 | 32,234 | 49,92% | −0,01% |
| GRU (đã chọn) | 4H | 4.449 | 21,432 | 32,194 | 50,84% | −0,01% |

Ghi nhận trong `artifacts/metrics/deep_learning/test_evaluation_record.json` (`selection_fingerprint 01bceb124a1c3570`); không tuning lại sau khi xem Test. Lưu ý: dự đoán Test của XGBoost đến từ model refit Train+Validation (đúng model đã chọn ở Prompt #5), còn LSTM/GRU là model fit trên Train với early stopping trên Validation.

### 16.5. Kiểm định và chẩn đoán

**Diebold-Mariano** (chênh lệch sai số tuyệt đối so với Naive trên cùng mẫu, phương sai HAC Bartlett, lag = max(h, n^(1/3))):

| | Validation: Δ MAE (USD), p | Test: Δ MAE (USD), p |
|---|---|---|
| GRU 1H | −0,0029, p = 0,077 | +0,0014, p = 0,42 |
| LSTM 1H | −0,0021, p = 0,46 | +0,0091, p = 0,13 |
| GRU 4H | −0,0270, p = 0,22 | +0,0014, p = 0,94 |
| LSTM 4H | −0,0196, p = 0,25 | +0,0025, p = 0,83 |

Không chênh lệch nào có ý nghĩa ở mức 5%. (Tính ad hoc từ các file dự đoán đã lưu, chưa phải một phần của pipeline.)

**Mạng gần như dự đoán "không đổi"**: độ lệch chuẩn của return dự đoán chỉ bằng 0,7–4,6% độ lệch chuẩn return thực tế (ví dụ GRU 1H trên Test: 0,0027% so với 0,36%); tương quan giữa return dự đoán và thực tế từ 0,000 đến +0,049. Trên Validation, 75–78% dự đoán là "tăng" trong khi 52–54% số nến thực sự tăng – dấu vết của xu hướng tăng giá trong Train. Dự đoán từ cửa sổ mới nhất (`--latest`) cũng chỉ lệch giá hiện tại ±0,001–0,014%.

**Overfitting**: với cấu hình được chọn, loss train (đã scale) giảm từ 0,91 xuống 0,33 sau 13 epoch ở 4H, trong khi validation loss tăng từ 1,20 lên 2,24. Model được giữ là model của epoch 1, khi nó mới chỉ lệch rất ít khỏi Naive: MAE in-sample trên Train / Naive = 0,997–1,001. Ở 4H, gradient clipping hoạt động ở ~77% số batch (1H: 3–27%).

**Sai số theo volatility regime** (Validation, MAE USD, thấp / trung bình / cao): GRU 1H 3,43 / 3,75 / 6,34 so với Naive 3,43 / 3,76 / 6,34; GRU 4H 7,50 / 8,22 / 13,04 so với Naive 7,50 / 8,24 / 13,09. Sai số ở nhóm biến động cao gần gấp đôi nhóm thấp với mọi model; chênh lệch giữa model nhỏ hơn nhiều so với chênh lệch giữa các nhóm.

**Thời gian train** (GPU, trung bình 16 trial mỗi loại): LSTM 3,51 giây/epoch, GRU 3,83 giây/epoch; theo horizon: LSTM 3,95 (1H) / 3,07 (4H), GRU 3,16 (1H) / 4,51 (4H). Thứ tự đảo ngược giữa các horizon nên không có khác biệt tốc độ nhất quán. Với mạng nhỏ thế này, thời gian bị chi phối bởi việc dựng batch trên CPU và chi phí khởi chạy kernel, không phải số tham số.

## 17. Deep Learning Research Findings

**LSTM hay GRU có Validation MAE tốt hơn?** GRU, ở cả hai horizon (1H: 4,9316 so với 4,9325 USD; 4H: 10,386 so với 10,393 USD trên mẫu chung). Chênh lệch chỉ 0,001–0,007 USD và không có ý nghĩa thống kê; trên Test thứ tự vẫn giữ nhưng hai model cùng ngang Naive.

**Sequence length 24, 48 hay 72?** 1H: L = 24 tốt nhất cho cả hai mạng, nhưng mọi L đều nằm trong khoảng −0,3% đến 0% so với Naive. 4H: L = 48 tốt nhất (+0,19% LSTM, +0,26% GRU), L = 72 kém nhất (−0,49% / −0,08%). Không có xu hướng "càng nhiều lịch sử càng tốt". L = 72 vừa mất nhiều mẫu nhất, vừa thường kéo dài qua cuối tuần.

**Deep Learning có cải thiện so với XGBoost không?** So với XGBoost Return, có, nhưng chủ yếu vì LSTM/GRU **ít sai lệch hơn khỏi Naive**, không phải vì dự đoán tốt hơn. Trên Test, XGBoost Return kém Naive 0,78% (1H) và 1,73% (4H); LSTM/GRU kém 0,01–0,09%. Mạng học được cách dự đoán gần 0 (nhờ early stopping ở epoch 1), còn XGBoost Return mang theo độ lệch xu hướng lớn hơn.

**Mô hình nào tốt hơn Naive Baseline?** Không model nào trên Test. Trên Validation, LSTM/GRU tốt hơn 0,04–0,26%, nhưng con số này lạc quan: Validation vừa chọn epoch, vừa chọn cấu hình, vừa chọn model, và kiểm định Diebold-Mariano không có ý nghĩa (p ≥ 0,077). Trên Test, Naive có MAE thấp nhất ở cả 1H và 4H, và GRU đã chọn chỉ kém 0,01%. Kết luận: **không có bằng chứng nào cho thấy LSTM/GRU dự báo giá Close XAUUSD H1 tốt hơn Naive.**

**Có overfitting không?** Có, rất nhanh. Validation loss tăng ngay từ epoch 2 ở 27/32 trial, trong khi train loss tiếp tục giảm mạnh (4H: 0,91 → 0,33). Mạng đủ dung lượng để học thuộc nhiễu của Train; early stopping là cơ chế duy nhất giữ nó gần Naive.

**Learning curves cho thấy điều gì?** Không có giai đoạn nào validation loss giảm có ý nghĩa: đường validation gần như phẳng rồi đi lên, đường train đi xuống. Đây là dấu hiệu điển hình của tín hiệu rất yếu so với nhiễu. Validation loss (đã scale bằng độ lệch chuẩn của Train) ngay từ đầu đã khoảng 1,2–1,25 so với ~0,9 ở Train, vì Validation biến động mạnh hơn Train.

**1H và 4H có khác nhau không?** MAE 4H gấp khoảng 2,1 lần 1H (Validation 10,41 so với 4,94 USD; Test 21,43 so với 10,48), xấp xỉ √4 như bước ngẫu nhiên. Ở 4H mạng có lợi thế Validation lớn hơn một chút (+0,26% so với +0,06%) và overfit mạnh hơn, nhưng trên Test cả hai horizon cùng ở mức Naive.

**Thời gian train LSTM so với GRU?** Không có khác biệt nhất quán trên GPU này (3,51 so với 3,83 giây/epoch trung bình, đảo chiều theo horizon). Mỗi lần train mất 36–75 giây; toàn bộ 32 trial mất khoảng 26 phút. GRU có ít hơn 25% tham số nhưng điều đó không chuyển thành tốc độ ở quy mô này.

**Dự đoán return có phù hợp không?** Có, so với dự đoán trực tiếp giá: không có lỗi ngoại suy như XGBoost Direct, và đầu ra 0 tương ứng tự nhiên với Naive. Nhưng return H1 gần như không dự đoán được từ các feature hiện có, nên mô hình tối ưu theo MSE hội tụ về "dự đoán gần 0".

**Có đủ cơ sở để phát triển thành ứng dụng dự đoán thời gian thực không?** **Không**, nếu mục tiêu là dự báo tốt hơn Naive. Hạ tầng thì đã sẵn sàng: inference từ cửa sổ mới nhất, kiểm tra cửa sổ và lịch thị trường, load model an toàn. Dashboard có thể hiển thị các dự báo này, nhưng phải ghi rõ chúng không tốt hơn "giá hiện tại" và không phải tín hiệu giao dịch.

## 18. Hạn chế và hướng cải thiện

- **Validation dùng nhiều lần**: chọn epoch (early stopping), cấu hình (tuning) và model → MAE Validation lạc quan. Thử `early_stopping.monitor: train_tail` để Validation chỉ dùng cho việc chọn model.
- **Test không còn hoàn toàn mới**: đã được dùng để báo cáo XGBoost (Prompt #5). Một đánh giá độc lập cho toàn project cần một giai đoạn holdout tương lai chưa ai nhìn (dữ liệu sau 2026-11-13) hoặc walk-forward nhiều lần.
- **Thay đổi chế độ thị trường**: biến động Test gấp ~1,8 lần Train; mức giá tăng gấp đôi.
- **Lịch broker** chỉ được mô tả bằng hai lịch đã quan sát; ngày lễ vẫn là gap chưa phân loại và bị loại khỏi cửa sổ.
- **Cùng bộ feature với XGBoost**: không có biến ngoại sinh (USD index, lợi suất thực, lịch tin tức, khối lượng thật). Đây là hướng có cơ sở nhất nếu muốn tìm tín hiệu.
- **Loss khác tiêu chí**: train bằng MSE nhưng chọn bằng MAE; thử Huber/L1 (`loss: huber`).
- **Kiểm định thống kê**: Diebold-Mariano mới được tính ad hoc; nên đưa vào `evaluation/` để báo cáo tự động.
- **Bất định do seed**: một seed cho mỗi cấu hình; lợi thế cỡ 0,1% có thể đổi dấu khi đổi seed. Nên lặp nhiều seed rồi báo cáo trung bình và độ lệch.
- **Đổi mục tiêu thay vì đổi kiến trúc**: biến mục tiêu đã chuẩn hóa theo volatility (return/ATR), dự báo phân phối (quantile) thay vì điểm, hoặc dự báo biến động thay vì hướng. Trên dữ liệu này, biến động cho thấy cấu trúc rõ hơn (sai số tăng gấp đôi ở nhóm biến động cao).
