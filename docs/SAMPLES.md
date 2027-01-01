# 測試素材說明

執行 `docker compose run --rm analyze samples` 會從維基共享資源下載三段影片，核對 SHA-256 後放入 `data/input`，再製作測試片段。影片不放進版本庫。這些影片**不是面拉**，只用來驗證技術流程。

| 檔案 | 作者 | 授權 | 來源 |
|---|---|---|---|
| `sample_press.webm` 肩推，背面 | FitnessScape | CC BY 3.0 | [Wikimedia Commons](https://commons.wikimedia.org/wiki/File:Shoulder_press_-_exercise_demonstration_video.webm) |
| `sample_row.webm` 俯身划船，正面 | FitnessScape | CC BY 3.0 | [Wikimedia Commons](https://commons.wikimedia.org/wiki/File:Bent-over_row_-_exercise_demonstration_video.webm) |
| `sample_pulldown.webm` 滑輪下拉，背面 | Andrew Kwong | CC BY 3.0，**該頁標示授權待複查** | [Wikimedia Commons](https://commons.wikimedia.org/wiki/File:Common_Lat_Pulldown_Mistakes.webm) |

公開散布或錄製展示影片前，請重新確認授權並標示作者。`sample_press` 與 `sample_row` 的內容約每 0.1 秒才換一次畫面，時間判讀的精細度受此限制。

## 由範例製作的片段

| 檔案 | 做法 | 用途 |
|---|---|---|
| `variant_slow.mp4` | 肩推放慢 1.6 倍 | 變速仍能對齊，並保留真實時間差 |
| `variant_vfr.mp4` | 肩推中段放慢 2 倍 | 可變幀率的時間正確 |
| `variant_mirror.mp4` | 肩推左右翻轉 | 自拍鏡像、量測誤差 |
| `variant_occluded.mp4` | 用色塊遮住右臂 | 遮擋時不可判定 |
| `variant_cropped.mp4` | 裁掉畫面右側 | 手臂漏出畫面時不可判定 |
| `variant_pulldown_rep.mp4` | 下拉影片中的一次動作 | 與肩推是不同人，同為背面 |
| `variant_rotated.mp4` | 上一段改成橫放像素加旋轉標記 | 手機直拍影片 |
