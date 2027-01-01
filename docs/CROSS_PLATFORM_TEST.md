# 跨平台測試步驟

適用 Windows、Intel Mac 和 Apple Silicon Mac。每台電腦用相同指令。只需安裝 Docker Desktop，不需要 Python、Node.js 或 FFmpeg。全程約 15 分鐘，視網路速度而定。

## 步驟

1. 取得專案資料夾，不需要帶 `data`。啟動 Docker Desktop，在專案資料夾開啟終端機。
2. 記錄主機與容器架構。Apple Silicon 應顯示 `aarch64`，Windows 和 Intel Mac 應顯示 `x86_64`。

```powershell
docker info --format "{{.OSType}} {{.Architecture}} CPU={{.NCPU}} MEM={{.MemTotal}}"
```

3. 建置並啟動。

```powershell
docker compose up -d --build --wait
```

4. 下載範例並製作片段。

```powershell
docker compose run --rm analyze samples
```

5. 記錄首次分析的時間與記憶體。輸出最後兩行就是需要的數字。

```powershell
docker compose run --rm analyze video sample_press.webm --view back
```

6. 執行全部測試。最後一行應為 `150 passed`，沒有 `skipped`。`比對 27 項，最大差距 …` 是和 Windows 實機的差距。

```powershell
docker compose run --rm test -q -s
```

7. 開啟 <http://localhost:3300>。示範選 `data/input/sample_press.webm`，本人選 `data/input/variant_pulldown_rep.mp4`，拍攝面選「背面」。
   - 示範應找到 2 次動作，本人 1 次，拍攝角度色條全部是「背面」。
   - 示範停在 0.90 秒按「從這裡開始」，停在 3.50 秒按「到這裡結束」，再按「用這個範圍比較」。
   - 「頂點」應約為示範 2.37 秒、本人 1.85 秒。按下「頂點」，兩邊都應停在手最低的畫面，骨架貼合手臂。
   - 按「從動作起點一起播放」，骨架應跟著人移動，沒有明顯延遲。
8. 重新啟動，再重新整理剛才的頁面。結果和選好的範圍（0.90 ～ 3.50）應該都還在，首頁的「歷史紀錄」也有這一筆。

```powershell
docker compose restart
```

9. 測完關閉。

```powershell
docker compose down
```

## 回報格式

請複製填寫。沒有做的項目寫「未測」，不要估計。失敗時附上完整錯誤訊息，以及 `docker compose logs backend` 的最後 50 行。

```text
電腦型號與處理器：
記憶體：
作業系統版本：
Docker Desktop 版本：
步驟 2 輸出：
步驟 3 建置：成功／失敗，約幾分鐘：
步驟 5 有效追蹤比例：
步驟 5 耗時與峰值記憶體：
步驟 6 結果（passed / failed / skipped）：
步驟 6 和 Windows 的最大差距：
步驟 7 瀏覽器與版本：
步驟 7 頂點時間：示範     秒，本人     秒
步驟 7 骨架是否貼合、跳轉是否正確：
步驟 8 重新啟動後紀錄與範圍是否還在：
錯誤訊息：
```
