# Naive Baseline & XGBoost – dự đoán Close XAUUSD H1 tại T+1H và T+4H

Tài liệu cho bước 03 (train) và 04 (đánh giá) của pipeline. Code nằm trong `src/gold_forecast/models/` và `src/gold_forecast/evaluation/`; script `scripts/03_train.py`, `scripts/04_evaluate.py`; notebook `notebooks/03_xgboost_training.ipynb`; cấu hình `configs/models.yaml`.

> Số liệu ở mục 15–16 lấy từ lần chạy thực tế ghi trong mục đó. Chạy lại pipeline thì đọc số mới trong `artifacts/metrics/xgboost/`.

## 1. Bài toán

Hồi quy chuỗi thời gian có giám sát (supervised time-series regression):

- **Input**: 130 feature tại nến H1 mở lúc `t` (price action, chỉ báo kỹ thuật, momentum, volatility, lag, rolling, thời gian – xem [feature_engineering.md](feature_engineering.md)). Mọi feature chỉ dùng các nến có `open time <= t`.
- **Thời điểm dự đoán**: `prediction_origin = t + 1h` (lúc nến `t` đóng).
- **Output**: Close của nến mở lúc `t + h` với `h ∈ {1, 4}` giờ, tức `target_close_1h`, `target_close_4h`. Target căn theo **giờ đồng hồ UTC**, không phải `shift(-h)` theo dòng: nếu một trong các nến `t+1h … t+h` không tồn tại (cuối tuần, nghỉ giữa phiên, thiếu dữ liệu) thì mẫu đó không có nhãn (`use_<h>h = False`) và bị loại khỏi train/đánh giá của horizon đó. Số hàng bị loại và lý do được log và ghi trong `artifacts/metrics/xgboost/training_summary.json` (`row_reports`).
- Target và các cột metadata (`target_*`, `target_time_*`, `target_available_*`, `use_*`) nằm cùng file với feature, nên model **chỉ chọn input theo tên** từ schema đã lưu (`feature_columns` / `feature_sets`), không bao giờ lấy "mọi cột số".

## 2. Các mô hình

| Tên | Loại | Target học | Đổi ra giá Close | Feature set |
|---|---|---|---|---|
| `naive_1h`, `naive_4h` | Persistence | – | `close(t)` | chỉ `close` |
| `xgb_direct_1h`, `xgb_direct_4h` | `XGBRegressor` | `target_close_<h>h` (USD) | dự đoán trực tiếp | `all` (130) |
| `xgb_return_1h`, `xgb_return_4h` | `XGBRegressor` | `target_return_<h>h` | `close(t) * (1 + r̂)` | `scale_free` (80) |

- **Naive Baseline** (`models/baseline.py`): dự đoán giá tương lai bằng giá đóng cửa hiện tại. Không cần fit. Đây là đối chứng bắt buộc: giá vàng gần như một bước ngẫu nhiên ở khung H1, nên "ngày mai giống hôm nay" là một mức chuẩn rất khó vượt.
- **Direct Price**: model học thẳng mức giá. Cần các feature mức giá (close, EMA, lag của close…). Hạn chế cấu trúc: cây quyết định **không ngoại suy** – dự đoán luôn nằm trong khoảng giá trị target đã thấy khi train. Khi giá ở Validation/Test vượt đỉnh của Train, model direct bị "kẹt" ở mức trần.
- **Return Forecasting**: model học tỷ suất sinh lời `close(t+h)/close(t) - 1`, rồi đổi về giá. Dùng feature set `scale_free` (bỏ 50 feature mức giá USD) để model không phụ thuộc mức giá tuyệt đối. Return được nhân `return_target_scale = 1e4` (basis point) bên trong model để `reg_alpha`, `reg_lambda`, `min_child_weight` có thang đo hợp lý; dự đoán được chia lại trước khi dùng.

Bốn model XGBoost huấn luyện độc lập, `random_state = project.random_seed = 42`, `tree_method = hist`, CPU mặc định (`training.device: cpu | cuda | auto`). NaN trong feature được đưa vào XGBoost như giá trị thiếu (model học hướng rẽ mặc định), **không** đổi thành 0. Không dùng StandardScaler: cây quyết định không nhạy với thang đo; không có bước chuẩn hóa nào fit trên toàn bộ dữ liệu.

## 3. XGBoost hoạt động như thế nào

XGBoost (eXtreme Gradient Boosting) xây một chuỗi cây hồi quy nhỏ. Cây thứ `m` học phần sai số (gradient của hàm loss) còn lại sau `m-1` cây trước; dự đoán là tổng các cây nhân với `learning_rate`. Hàm mục tiêu có thêm phạt độ phức tạp (`reg_lambda` – L2, `reg_alpha` – L1 trên trọng số lá, `min_child_weight` – tối thiểu "khối lượng" mỗi lá), cùng với lấy mẫu dòng (`subsample`) và cột (`colsample_bytree`) để giảm overfitting.

**Vì sao chọn cho dữ liệu chuỗi thời gian dạng bảng**: feature đã được "làm phẳng" thành bảng (lag, rolling, chỉ báo), XGBoost xử lý tốt quan hệ phi tuyến và tương tác giữa feature, chịu được NaN, nhanh trên CPU, có feature importance để diễn giải, và là chuẩn mạnh trước khi thử Deep Learning.

**Hạn chế với giá vàng**: không ngoại suy (xem model direct); không có khái niệm thứ tự thời gian ngoài những gì feature mã hóa; dễ học nhiễu khi tín hiệu yếu (return H1 gần như không tự tương quan); quan hệ thay đổi theo chế độ thị trường (non-stationary) nên hiệu năng trên quá khứ không đảm bảo cho tương lai.

## 4. Train / Validation / Test

Split do bước 02b tạo (`data/processed/splits/`), chia theo `prediction_origin`, không xáo trộn, purge `split.purge_gap_hours = 4` giờ trước mỗi ranh giới:

| Tập | Vai trò ở bước 03/04 |
|---|---|
| Train | Fit model; tuning bằng CV nội bộ |
| Validation | Chấm top-3 cấu hình mỗi model; **chọn model** theo MAE Validation; báo cáo |
| Test | Chỉ đọc ở `04_evaluate.py --test`, **một lần**, sau khi lựa chọn đã được ghi |

`03_train.py` không bao giờ mở file test. Mọi frame đem fit/chấm đi qua `ensure_no_test_rows`; nếu cột `split` chứa `test` thì dừng (`TestDataAccessError`).

## 5. Hyperparameter Tuning – `models/tuning.py`

Cho từng model (objective × horizon):

1. **Ứng viên**: `default_params` + `n_iter = 15` cấu hình lấy mẫu bằng `sklearn.model_selection.ParameterSampler` (có seed) từ `param_distributions` (`n_estimators`, `max_depth`, `learning_rate`, `subsample`, `colsample_bytree`, `min_child_weight`, `reg_alpha`, `reg_lambda`).
2. **Purged walk-forward CV trong Train** (`cv_splits = 3`): 50% hàng train đầu tiên luôn nằm trong phần fit; 50% sau chia thành 3 khối liên tiếp. Fold `k` chấm trên khối `k` và fit trên mọi hàng **trước đó có `target_time` < origin đầu tiên của khối `k`**. Các hàng có nhãn "chạm" vào khối validation bị **purge** (số lượng ghi ở `cv_folds[].n_purged` trong registry). `TimeSeriesSplit` mặc định không làm việc này: một hàng fit sát ranh giới có nhãn quan sát bên trong khối validation (cửa sổ dự báo chồng lấn tới `h` giờ) sẽ rò rỉ. Không hàng nào sau khối validation được dùng.
3. Điểm mỗi ứng viên = trung bình MAE **giá Close dự đoán (USD)** qua 3 fold (model return được đổi ra giá trước khi chấm) – cùng thước đo với tiêu chí chọn model.
4. **Top-3** theo CV MAE được fit trên toàn bộ Train và chấm **một lần** trên Validation; MAE Validation thấp nhất được chọn. Validation chỉ được dùng một số lần cố định, có ghi lại (`n_validation_evaluations`), không lặp lại tùy ý.

Lịch sử: `artifacts/metrics/xgboost/tuning/<model>_cv_history.csv` (mọi ứng viên, MAE từng fold, thời gian) và `<model>_validation_candidates.csv`.

### Early stopping và refit trên Train + Validation

Không dùng early stopping. `n_estimators` là một hyper-parameter được tune như các tham số khác, nên không cần một tập dừng sớm riêng. Sau khi chọn cấu hình, model cuối cùng được **refit trên Train + Validation** với **cùng** tham số, kể cả số boosting rounds `n_estimators` (`training.final_fit: train_validation`), để học chế độ giá gần nhất. Test không bao giờ dùng để dừng sớm. Hai bản model được lưu:

- `artifacts/models/xgboost/validation_fit/<model>.json`: fit trên Train, là bản được chấm và chọn trên Validation;
- `artifacts/models/xgboost/<model>.json`: bản cuối cùng (Train + Validation), dùng cho Test và inference.

Đánh đổi: bản refit chưa từng được đánh giá trên Validation (vì đã học Validation), nên kết quả Test là thước đo độc lập duy nhất của nó. Đặt `final_fit: train` nếu muốn Test đánh giá đúng bản đã chọn.

## 6. Chỉ số đánh giá – `evaluation/metrics.py`

Mọi chỉ số giá tính bằng **USD/oz** trên giá Close thực tế, cho từng horizon riêng (không gộp 1H và 4H).

- **MAE** = `mean(|y - ŷ|)`: sai số tuyệt đối trung bình, dễ hiểu ("lệch trung bình bao nhiêu USD"), tiêu chí chọn model.
- **RMSE** = `sqrt(mean((y - ŷ)²))`: phạt nặng sai số lớn; RMSE ≫ MAE cho thấy có những cú sai lớn (tin tức, gap).
- **MAPE** (%): tham khảo.
- **Improvement vs Baseline** = `(MAE_baseline - MAE_model) / MAE_baseline × 100`. Dương = tốt hơn baseline, âm = kém hơn. Nếu `MAE_baseline = 0` thì trả về `None` (không định nghĩa), không thay bằng số tùy ý. Baseline và model luôn được chấm trên **cùng tập mẫu** (cùng `prediction_origin`).
- **Return MAE / RMSE** (đơn vị phân số) chỉ báo cáo cho model return; **không** so sánh với MAE USD.

### Directional Accuracy

`actual_change = actual_close - current_close`, `predicted_change = predicted_close - current_close`; hướng = `+1` nếu `> tol`, `-1` nếu `< -tol`, ngược lại `0` (`evaluation.directional_zero_tolerance = 0.0`, tức đúng bằng 0).

- Hàng có `actual_change = 0` (giá thực tế đi ngang) bị loại khỏi mọi chỉ số hướng – không có tăng/giảm để đúng hay sai.
- Hàng có `predicted_change = 0` là **"no call"**: dự báo không nêu hướng. Không bao giờ được tính là "tăng" (hay "giảm"). Bị loại khỏi accuracy, được thể hiện qua `coverage`, và tính là trượt trong recall.
- `directional_accuracy` = số hướng đúng / số hàng có cả hướng thực tế lẫn hướng dự đoán khác 0. Nếu không có hàng nào như vậy thì là **N/A** (`None`). Naive Baseline luôn dự đoán thay đổi = 0, nên Directional Accuracy của nó là **N/A**, không phải 0% hay 50%.
- `coverage` = tỷ lệ hàng có biến động thực tế mà model đưa ra hướng. Báo cáo thêm `n_evaluated`, precision/recall cho hướng tăng và giảm.

Directional Accuracy ~50% nghĩa là không hơn tung đồng xu. Lưu ý mất cân bằng: nếu tỷ lệ nến tăng là 52%, một model luôn đoán "tăng" đạt ~52% mà không có kỹ năng gì – hãy xem cùng precision/recall.

## 7. So sánh và lựa chọn mô hình – `evaluation/compare.py`

- Bảng so sánh: Model, Horizon, MAE, RMSE, MAPE, Directional Accuracy (N/A cho baseline), coverage, Improvement vs Baseline, Return MAE/RMSE (chỉ model return).
- **Tiêu chí chọn: MAE Validation**, riêng cho từng horizon, **có cả baseline trong danh sách ứng viên**: nếu không model XGBoost nào thắng baseline thì baseline được chọn. Các chỉ số khác chỉ là bổ sung. Không bao giờ chọn bằng Test.
- `train_vs_validation.csv`: MAE in-sample trên Train so với Validation để xem overfitting (tỷ lệ ≫ 1 ở XGBoost trong khi baseline ~1 là dấu hiệu học thuộc Train).
- **Sai số theo volatility regime**: ngưỡng tam phân vị (33%/67%) của `atr_14_pct` tính **trên Train** lúc train và lưu trong registry (`volatility_regimes`), rồi áp cho mọi split. Không dùng phân vị của Test.

## 8. Biểu đồ – `evaluation/visualization.py`

`python scripts/04_evaluate.py [--test]` ghi vào `artifacts/figures/xgboost/<split>/`:

| File | Nội dung |
|---|---|
| `01_actual_vs_predicted_1h.png` | Close thực tế vs dự đoán 1H (400 mẫu gần nhất) |
| `02_actual_vs_predicted_4h.png` | Như trên cho 4H |
| `03_prediction_scatter.png` | Thực tế vs dự đoán, đường y = x |
| `04_error_distribution.png` | Histogram sai số (USD) |
| `05_mae_comparison.png` | MAE các model và baseline |
| `06_rmse_comparison.png` | RMSE |
| `07_directional_accuracy.png` | Directional Accuracy, baseline hiển thị N/A |
| `08_feature_importance.png` | Top feature theo gain (model cuối cùng) |
| `09_residuals_over_time.png` | Sai số theo thời gian |
| `10_error_by_volatility_regime.png` | MAE theo nhóm biến động thấp/trung bình/cao |
| `actual_vs_predicted.html` | Bản Plotly tương tác |

Hai đường giá trông sát nhau **không** chứng minh model tốt: giá ở t+1h vốn rất gần giá ở t, nên ngay cả baseline cũng "bám" sát. Hãy đọc MAE so với baseline.

## 9. Lưu, load model và metadata – `models/registry.py`

```text
artifacts/models/xgboost/
├── xgb_direct_1h.json  xgb_direct_4h.json  xgb_return_1h.json  xgb_return_4h.json   # bản cuối cùng
├── validation_fit/<cùng tên>.json                                                    # bản fit trên Train
└── model_registry.json
```

Model lưu bằng `XGBRegressor.save_model(".json")` (định dạng chính thức, portable); khi load, tên và thứ tự feature trong file model được đối chiếu với metadata, lệch thì báo lỗi. `model_registry.json` chứa cho mỗi model: tên, loại, objective, horizon, target, danh sách feature theo thứ tự, version + fingerprint schema, khoảng thời gian train/validation/final fit, fingerprint dataset, hyper-parameter, seed, phiên bản XGBoost, thời điểm train (UTC), metrics Validation và in-sample, đường dẫn file, kết quả tuning và `selection_status` (`selected` / `not_selected`). Không chứa thông tin đăng nhập MT5. `selection_fingerprint` băm lựa chọn + tham số để biết Test được đánh giá với lựa chọn nào.

`04_evaluate.py` (Validation) load lại các model từ đĩa và kiểm tra chúng tái tạo đúng dự đoán Validation đã lưu lúc train (chênh lệch tối đa ≤ 1e-6 USD).

## 10. File dự đoán

`artifacts/predictions/{baseline,xgboost}/<model>_{validation,test}.{parquet,csv}` – mỗi model một file, không ghi đè lẫn nhau. Cột: `prediction_origin`, `target_time`, `horizon`, `current_close`, `actual_close`, `predicted_close`, `actual_return`, `predicted_return`, `error` (= dự đoán − thực tế), `absolute_error`, `model_name`, `objective`, `split`. Chỉ chứa mẫu có nhãn hợp lệ; `target_time = prediction_origin + h giờ` là giờ **đóng** của nến mục tiêu (ví dụ nến 09:00–10:00 → origin 10:00, target 1H là close nến 10:00–11:00, `target_time` 11:00), được kiểm tra khi ghi.

## 11. Chống Test leakage trong quy trình

1. `03_train.py` không đọc `test.parquet`; mọi bước fit/chấm kiểm tra cột `split`.
2. `04_evaluate.py --test` chỉ chạy khi registry có lựa chọn `completed` cho mọi horizon.
3. Sau khi chạy, `artifacts/metrics/xgboost/test_evaluation_record.json` được ghi (thời điểm, model đã chọn, MAE Test, `selection_fingerprint`). Từ đó `03_train.py` **từ chối** train/tune lại, trừ khi truyền `--retrain-after-test` – khi đó sự kiện được ghi vào `registry["history"]` với `after_test_evaluation: true` để minh bạch rằng đây là thí nghiệm mới, đã nhìn thấy Test.
4. Chạy `--test` lần nữa với cùng lựa chọn chỉ tái tạo cùng con số và được ghi là "re-run".

## 12. Data leakage trong dự báo chuỗi thời gian – tóm tắt

| Nguồn rò rỉ | Cách xử lý |
|---|---|
| Feature dùng nến tương lai | Cửa sổ right-aligned, kiểm tra tính lại trên dữ liệu bị cắt (bước 02b) |
| Target hoặc cờ availability lọt vào input | Chọn feature theo tên từ schema; test kiểm tra không cột `target_*`/`use_*` nào trong ma trận |
| Nhãn chồng lấn qua ranh giới split / fold | Purge 4h giữa các split; purge theo `target_time` trong CV |
| Chuẩn hóa/ngưỡng tính trên toàn bộ dữ liệu | Không scale; ngưỡng volatility tính trên Train |
| Chọn model bằng Test | Chọn bằng MAE Validation; Test một lần, có bản ghi khóa |
| `shift(-h)` qua cuối tuần | Target theo giờ đồng hồ, cần đủ nến liên tục |

## 13. Inference – `models/inference.py`

```powershell
python scripts/04_evaluate.py --latest
```

1. Load registry và các model **đã tồn tại** (không bao giờ train ở đây).
2. Load `data/processed/xauusd_h1_inference_ready.parquet`, đối chiếu fingerprint schema với lúc train; thiếu feature hay schema khác thì báo lỗi.
3. Lấy hàng mới nhất có đủ feature, dự đoán với mọi model của mỗi horizon, ghi rõ loại (`direct` / `return` / `baseline`) và model nào được chọn trên Validation.
4. Kiểm tra cửa sổ dự báo theo lịch thị trường đã biết (cuối tuần, nghỉ giữa phiên – `quality.GapRules`): nếu có nến nằm trong khoảng đóng cửa thì **không** đưa ra con số (`status = market_closed_in_horizon`), vì model chỉ được train trên các horizon liên tục. Ngày lễ/đóng cửa riêng của broker không thể loại trừ (không có lịch broker).
5. Không kết nối MT5: nếu dữ liệu đã cũ, `target_time` có thể đã qua và kết quả được đánh dấu `target_time_passed` (dự báo lịch sử, không phải thời gian thực). Muốn dự báo mới thì chạy lại 01 → 02_eda → 02b.

Output: `artifacts/predictions/xgboost/latest_forecast.json` (`prediction_origin`, `target_time`, `predicted_close`, `predicted_return`, `status`, ghi chú). Không có tín hiệu BUY/SELL.

## 14. Cách đọc kết quả

- So **Improvement vs Baseline** trước tiên. Ở khung H1, cải thiện vài phần trăm MAE đã là đáng kể; âm nghĩa là model tệ hơn việc "không làm gì".
- So 1H và 4H riêng: sai số 4H lớn hơn là tự nhiên (giá đi xa hơn), nên so mỗi horizon với baseline của chính nó.
- MAE Validation là số dùng để chọn; MAE Test là ước lượng độc lập cuối cùng. Test tệ hơn Validation nhiều → chế độ thị trường đã thay đổi hoặc lựa chọn đã overfit Validation.
- Directional Accuracy gần 50% → không có khả năng đoán hướng có ý nghĩa.
- MAE thấp **không** có nghĩa là có thể giao dịch có lãi: chưa tính spread, trượt giá, phí, và sai số đúng vào lúc biến động mạnh mới quan trọng.

## 15. Kết quả thực tế (chạy ngày 2026-11-13)

Dữ liệu: `data/interim/xauusd_h1_cleaned.parquet` (MetaQuotes-Demo, 40.438 nến, 2020-01-02 → 2026-11-13 05:00 UTC), schema v1 `401cc5b32489859d`, dataset (train+validation) `a980080725086c11`. XGBoost 3.4.1, scikit-learn 1.9.1, CPU, seed 42. Tuning bật (16 ứng viên × 3 fold mỗi model), `final_fit: train_validation`. Tổng thời gian train khoảng 14 phút.

| Tập | `prediction_origin` | Mẫu 1H | Mẫu 4H | Close (USD) |
|---|---|---|---|---|
| Train | 2020-01-14 → 2024-10-17 | 26.922 | 23.225 (bỏ 3.697) | 1.455 – 2.687 |
| Validation | 2024-10-17 → 2025-10-27 | 5.766 | 4.965 (bỏ 801) | 2.544 – 4.378 |
| Test | 2025-10-27 → 2026-11-13 | 5.770 | 4.955 | 3.870 – 5.563 |

Mẫu 4H bị bỏ vì một trong các nến `t+1h…t+4h` rơi vào cuối tuần / nghỉ giữa phiên (`use_4h = False`). CV purge 1 hàng (1H) và 4 hàng (4H) ở mỗi fold – đúng bằng số nhãn chồng lấn qua ranh giới.

### 15.1. Validation (dùng để chọn model)

| Model | Horizon | MAE (USD) | RMSE (USD) | Directional Accuracy | Improvement vs Baseline |
|---|---|---|---|---|---|
| Naive | 1H | **4,907** | 7,409 | N/A | 0% |
| XGBoost Direct | 1H | 497,555 | 641,180 | 48,27% | −10.039,69% |
| XGBoost Return | 1H | 4,922 | 7,449 | 49,99% | −0,30% |
| Naive | 4H | **10,410** | 15,306 | N/A | 0% |
| XGBoost Direct | 4H | 504,898 | 648,474 | 46,54% | −4.749,91% |
| XGBoost Return | 4H | 10,424 | 15,290 | 51,90% | −0,13% |

**Lựa chọn (chỉ theo MAE Validation): `naive_1h` cho 1H, `naive_4h` cho 4H.** Không model XGBoost nào thắng baseline. Model load lại từ đĩa tái tạo đúng dự đoán Validation (chênh lệch tối đa 0,00 USD).

Hyper-parameter được chọn: `xgb_return_1h` – 600 cây, depth 4, lr 0,01, colsample 0,7, min_child_weight 5, reg_lambda 10 (hạng CV 2); `xgb_return_4h` – 400 cây, depth 5, lr 0,01, reg_alpha 1, reg_lambda 10 (hạng CV 3); `xgb_direct_*` – 400 cây, depth 4, lr 0,05, min_child_weight 5 (hạng CV 1). Tuning hội tụ về cấu hình **regularize mạnh, learning rate nhỏ** cho model return, tức là kéo dự đoán về gần 0.

### 15.2. Final Test (chạy một lần lúc 2026-11-13T15:35:26Z, sau khi đã chọn)

| Model | Horizon | MAE (USD) | RMSE (USD) | Directional Accuracy | Improvement vs Baseline |
|---|---|---|---|---|---|
| Naive | 1H | **10,434** | 16,412 | N/A | 0% |
| XGBoost Direct | 1H | 279,782 | 408,610 | 49,89% | −2.581,32% |
| XGBoost Return | 1H | 10,511 | 16,634 | 51,15% | −0,73% |
| Naive | 4H | **21,433** | 31,865 | N/A | 0% |
| XGBoost Direct | 4H | 272,181 | 394,723 | 49,47% | −1.169,91% |
| XGBoost Return | 4H | 21,852 | 32,287 | 51,40% | −1,95% |

Test xác nhận kết quả Validation: model đã chọn (Naive) vẫn tốt nhất ở cả hai horizon. Ghi nhận trong `artifacts/metrics/xgboost/test_evaluation_record.json` (`selection_fingerprint 9809269bf0264ee3`); không tuning lại sau khi xem Test.

### 15.3. Phân tích lỗi

**Model Direct – lỗi ngoại suy, không phải nhiễu.** Đỉnh giá trong Train là 2.687 USD; 83,6% số nến Validation nằm trên mức đó. Dự đoán của `xgb_direct_1h` (bản fit trên Train) không bao giờ vượt 2.680 USD, nên sai số ≈ khoảng cách giữa giá thật và trần cũ (~500 USD). Bản refit trên Train+Validation có trần 4.378 USD; ở Test, 48,8% số nến vượt trần này. Biểu đồ `09_residuals_over_time.png` (test) cho thấy sai số ≈ 0 khi giá còn trong vùng đã học và giảm sâu tới −1.200 USD khi giá vượt lên (01–03/2026). Ở trong mẫu (Train), `xgb_direct_4h` có MAE 4,62 USD so với 5,33 USD của Naive – tốt hơn 13% *trên dữ liệu đã học*, nhưng vô dụng ngoài mẫu.

**Model Return – gần như là Naive.** Độ lệch chuẩn của return dự đoán chỉ bằng ~1/10 return thực tế (1H: 0,022% so với 0,222%; 4H: 0,070% so với 0,455% trên Validation), tương quan giữa return dự đoán và thực tế ≈ 0 (Validation 1H 0,006, 4H 0,075; Test 1H −0,039, 4H 0,020). Model học được rằng cách tốt nhất để giảm MAE là dự đoán gần 0, cộng một độ lệch hướng nhỏ. Trên Validation nó dự đoán "tăng" ở 74–76% số mẫu trong khi chỉ 52–54% mẫu thực sự tăng – dấu vết của xu hướng tăng giá vàng trong Train (2020–2024). Độ lệch đó tốn MAE, nên kết quả kém Naive một chút.

**Directional Accuracy** của mọi model XGBoost nằm trong khoảng 46,5–51,9%, ngang tỷ lệ cơ sở (Validation: 51,8% nến 1H tăng; Test: 50,0%). Precision hướng tăng/giảm 46–54%. Không có khả năng đoán hướng có ý nghĩa.

**Sai số theo volatility regime** (ngưỡng ATR14/close từ Train: 0,215% / 0,274%):

| Validation, MAE (USD) | Thấp | Trung bình | Cao |
|---|---|---|---|
| Số mẫu 1H | 1.195 | 1.838 | 2.733 |
| Naive 1H | 3,40 | 3,77 | 6,33 |
| XGBoost Return 1H | 3,41 | 3,77 | 6,36 |
| Naive 4H | 7,38 | 8,28 | 13,26 |
| XGBoost Return 4H | 7,38 | 8,28 | 13,29 |

Sai số ở nhóm biến động cao gần gấp đôi nhóm thấp, với mọi model. Ở Test, 97,2% số mẫu thuộc nhóm "cao" theo ngưỡng của Train (volatility return 1H của Test / Train = 1,77), nên bảng regime của Test gần như chỉ có một nhóm – bản thân điều đó là bằng chứng về thay đổi chế độ thị trường. MAE Test của Naive (10,43 USD) gấp ~2 lần Validation (4,91 USD) cũng vì lý do này, không phải vì lựa chọn bị overfit.

**Overfitting** – MAE trong mẫu (Train) so với Validation:

| Model | MAE Train | MAE Validation | Tỷ lệ |
|---|---|---|---|
| naive_1h | 2,461 | 4,907 | 1,99 |
| xgb_return_1h | 2,392 | 4,922 | 2,06 |
| xgb_direct_1h | 2,457 | 497,555 | 202,5 |
| naive_4h | 5,334 | 10,410 | 1,95 |
| xgb_return_4h | 5,084 | 10,424 | 2,05 |
| xgb_direct_4h | 4,622 | 504,898 | 109,2 |

Tỷ lệ ~2 của Naive (model không có tham số) cho thấy phần lớn chênh lệch đến từ việc Validation biến động mạnh hơn (giá cao hơn → biến động USD lớn hơn), không phải từ overfitting. Model Return tốt hơn Naive 2,8% (1H) và 4,7% (4H) trong mẫu nhưng kém hơn ngoài mẫu → **overfitting nhẹ**: các mẫu hình học được trên Train không lặp lại.

## 16. Research Findings

**XGBoost có thực sự tốt hơn Naive Baseline không?** Không. Trên Validation (tập dùng để chọn) và Test (đánh giá một lần), Naive có MAE thấp nhất ở cả 1H và 4H. Model Return tốt nhất kém Naive 0,13–0,30% trên Validation và 0,73–1,95% trên Test; model Direct kém hàng nghìn phần trăm. Kết quả phù hợp với giả thuyết giá vàng H1 gần như bước ngẫu nhiên đối với bộ 130 feature kỹ thuật này.

**Dự đoán trực tiếp Close hay dự đoán Return tốt hơn?** Return tốt hơn rất nhiều (4,92 so với 497,6 USD MAE ở 1H Validation). Dự đoán trực tiếp mức giá bằng cây quyết định thất bại về cấu trúc khi giá vượt khoảng đã thấy lúc train – điều chắc chắn xảy ra với một tài sản có xu hướng như vàng. Mọi mô hình sau này nên dự đoán return/thay đổi giá rồi quy đổi về Close.

**Dự đoán 1H hay 4H có sai số lớn hơn?** 4H, khoảng gấp 2,1 lần 1H (Naive: 10,41 so với 4,91 USD trên Validation; 21,43 so với 10,43 USD trên Test), xấp xỉ quy luật √4 = 2 của bước ngẫu nhiên. So với baseline của chính nó, XGBoost Return 4H kém Naive ít hơn ở Validation (−0,13% so với −0,30%) nhưng nhiều hơn ở Test (−1,95% so với −0,73%) – không có horizon nào cho thấy lợi thế ổn định.

**Feature nào quan trọng nhất với XGBoost?** Model Direct dựa gần như hoàn toàn vào feature mức giá: `close_max_24`, `sma_50`, `close_max_12`, `close_mean_6` (1H, ~51% tổng gain); `sma_20`, `close_min_12`, `close_mean_48` (4H). Model Return có importance trải đều (feature đứng đầu chỉ chiếm 2–3% gain): `elapsed_hours_lag_4`, `close_range_position_6`, `hour_cos`, `close_zscore_6` (1H); `return_std_24`, `roc_12`, `day_sin`, `tick_volume_mean_24`, `macd_line_norm` (4H). Phân bố phẳng như vậy, cùng thứ hạng thay đổi giữa bản fit trên Train và bản refit, cho thấy không có feature nào mang tín hiệu mạnh – model đang khớp nhiễu. Gain không chứng minh khả năng dự đoán ngoài mẫu.

**Mô hình có dấu hiệu overfitting không?** Có, ở mức nhẹ với model Return (tốt hơn Naive 2,8–4,7% trong mẫu, kém hơn ngoài mẫu). Model Direct là trường hợp nặng hơn: thất bại ngoại suy, kèm theo việc tốt hơn Naive 13% trên Train (4H). Tuning tự chọn regularization mạnh (`reg_lambda` 10, `learning_rate` 0,01) cho model Return, phù hợp với việc tín hiệu rất yếu.

**Sai số có tăng trong giai đoạn volatility cao không?** Có. Trên Validation, MAE nhóm biến động cao gấp ~1,8–1,9 lần nhóm thấp với mọi model (1H Naive: 6,33 so với 3,40 USD). XGBoost không giảm được sai số ở bất kỳ nhóm nào. Test gần như toàn bộ ở chế độ biến động cao (97% theo ngưỡng Train), và MAE Test gấp đôi Validation.

**Kết quả có đủ cơ sở để tiếp tục nghiên cứu Deep Learning không?** Có, nhưng chỉ như một **thí nghiệm có giả thuyết rõ ràng và tiêu chí dừng**, không phải với kỳ vọng sẽ thắng. XGBoost trên feature bảng không tìm được tín hiệu vượt Naive; LSTM/GRU chỉ đáng thử nếu kiểm định một giả thuyết khác – ví dụ mẫu hình theo chuỗi mà feature bảng không mã hóa được. Điều kiện bắt buộc: dự đoán return (không phải mức giá), chuẩn hóa chỉ fit trên Train, cùng split và cùng tập mẫu, cùng Naive Baseline và tiêu chí MAE Validation. Kết quả "không thắng Naive" cũng là một kết luận nghiên cứu hợp lệ.

## 17. Hạn chế và hướng cải thiện

- **Thay đổi chế độ thị trường**: giá Validation/Test vượt xa vùng giá của Train, biến động Test gấp 1,77 lần Train. Ngưỡng regime tính trên Train không còn phân nhóm được Test.
- **Không có kiểm định thống kê**: chênh lệch −0,13% đến −1,95% chưa được kiểm định ý nghĩa (ví dụ Diebold-Mariano với sai số HAC). Nên bổ sung trước khi kết luận model A "khác" model B.
- **Một lần chia cố định**: một Validation và một Test, mỗi tập ~1 năm. Walk-forward nhiều lần (refit định kỳ) sẽ cho ước lượng ổn định hơn.
- **Model cuối là bản refit** trên Train+Validation, chưa được đánh giá trên Validation; Test là thước đo duy nhất của nó.
- **Feature**: chỉ dữ liệu giá/volume của chính XAUUSD (tick volume của broker demo). Chưa có biến ngoại sinh (DXY, lợi suất thực, lịch tin tức), có thể là nguồn tín hiệu thực sự nếu có.
- **Lịch giao dịch**: inference chỉ kiểm tra cuối tuần / nghỉ giữa phiên đã biết; ngày lễ của broker không kiểm tra được.
- **Môi trường**: lần chạy này dùng Python 3.13.7 trong `.venv` (project nhắm tới 3.11); kết quả có thể chênh nhỏ ở môi trường khác.
- Có thể thử thêm (vẫn chọn bằng Validation): loss `reg:absoluteerror` hoặc Huber (khớp với tiêu chí MAE), bỏ feature lịch/volume yếu, target là thay đổi chuẩn hóa theo ATR, hoặc ensemble "Naive + hiệu chỉnh nhỏ". Lưu ý: mọi thí nghiệm mới sau khi đã xem Test phải chạy với `--retrain-after-test` (được ghi lại) và cần một giai đoạn Test mới để đánh giá trung thực.

## 18. Bước tiếp theo – Prompt #6: LSTM & GRU

Gợi ý phạm vi:

1. Dùng lại `models/inputs.py` (schema, `use_<h>h`, chặn hàng Test), split và Naive Baseline hiện có; cùng tiêu chí MAE Validation, cùng tập mẫu với XGBoost để so sánh trực tiếp.
2. Cửa sổ chuỗi `recurrent.sequence_length = 48` nến **liên tục theo thời gian** (không nối qua gap cuối tuần, hoặc đưa `elapsed_hours` vào input); một mẫu chỉ hợp lệ nếu cả cửa sổ và nhãn đều hợp lệ.
3. Target là return (hoặc return chuẩn hóa theo volatility); feature set `scale_free`; `TrainOnlyScaler` fit trên Train.
4. LSTM và GRU chung `models/lstm_model.py` (`cell_type`); early stopping trên một khối cuối của Train (đã purge), không dùng Validation để dừng sớm nếu Validation dùng để chọn model; seed cho PyTorch.
5. Báo cáo cùng định dạng (bảng so sánh, 10 biểu đồ, registry), cộng kiểm định Diebold-Mariano so với Naive.
6. Câu hỏi nghiên cứu: mô hình chuỗi có khai thác được cấu trúc mà XGBoost trên feature bảng bỏ lỡ không – và nếu không, dừng lại ở kết luận đó.
