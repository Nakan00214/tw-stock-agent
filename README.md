# 台股 AI 每日投資簡報 Agent (`tw-stock-agent`)

這是一個**不做自動下單**、專注於幫你**每日自動整理台股情報並推播到 WhatsApp（與選用通知管道）**的 AI 研究助手。

系統會把繁雜的盤後與國際資料先做量化篩選與風險計算，再透過你選定的 AI 模型（支援 **Gemini / OpenAI / Claude / Ollama**，無 API Key 亦可降級為量化規則引擎）**濃縮整理成條理清晰的行動簡報**，回答你每天最關心的問題：

1. **今日重點與大盤水位**：加權／櫃買、美股費半、台積電 ADR、台幣匯率與三大法人動向。
2. **持股診斷：要不要賣？為什麼賣？賣的好處是什麼？**
   - 依你的持股成本與防守價，計算估算稅後損益（計入手續費與證交稅）、均線位置、RSI 過熱度、法人籌碼與月營收動能。
   - 明確給出 `建議賣出 / 分批減碼 / 觀察警戒 / 續抱` 判斷，條列**賣出理由**與**賣出的具體好處**（如鎖定獲利、降低高乖離回檔風險、釋放資金換強勢股），以及若續抱的防守價位。
3. **精選買進觀察：可以買什麼？為什麼買？**
   - 掃描觀察名單、權值主流股與當日三大法人買超前段班（上市 TWSE + 上櫃 TPEx），以 **趨勢動能（30）＋法人籌碼（30）＋基本面營收估值（25）＋催化風控（15）** 評分挑出前 3 名候選。
   - 條列買進理由、觀察進場區間與失效停損價。

---

## 專案結構

```text
tw-stock-agent/
├── config/
│   ├── portfolio.yaml      # 填入你的實際持股（代號、股數、成本）與觀察名單
│   └── settings.yaml       # 風控門檻、評分權重、推播格式設定
├── src/tw_stock_agent/
│   ├── collectors/         # TWSE / TPEx OpenAPI + T86/BFI82U + Yahoo Macro + Google News
│   ├── analysis/           # 技術指標、持股賣出診斷引擎、多因子選股
│   ├── llm/                # 多模型通用客戶端 (Gemini / OpenAI / Claude / Ollama)
│   ├── reporting/          # WhatsApp 手機精簡版、Markdown 完整版、HTML 儀表板
│   └── notifiers/          # WhatsApp (Cloud API / CallMeBot / Twilio) + Telegram / Discord / Email
└── .github/workflows/
    └── daily_brief.yml     # 週一至週五 15:25 台灣時間自動執行與推播
```

---

## 快速開始（本機測試）

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pip install -e .

# 1) 離線示範資料快速測試（不發送推播，只產出報告到 reports/）
tw-stock-agent run --offline-demo --dry-run

# 2) 真實連線抓取最新台股資料（不發送推播，查看 reports/latest_whatsapp.txt 與 reports/latest.html）
tw-stock-agent run --dry-run
```

---

## 設定你的持股與觀察名單

編輯 `config/portfolio.yaml`：

```yaml
holdings:
  - code: "00981A"
    name: "主動統一台股增長"
    shares: 535
    market: "TWSE"
  - code: "QQQ"
    name: "Invesco QQQ Trust"
    shares: 1.94466
    market: "US"
    # avg_cost、target_price、custom_stop_loss 皆為選填；未填成本時會自動改以線型與籌碼進行診斷
```

> 支援台股個股／主動與被動 ETF（含零股）及美股／美股 ETF（含小數股如 `1.94466`）；若目前空手，把 `holdings:` 改為 `holdings: []` 即可。

---

## WhatsApp 推播設定說明（重要）

系統支援三種 WhatsApp 推播模式，只需設定其中一種環境變數即可：

### 方式 A：Meta 官方 WhatsApp Cloud API（最正規、適合長期穩定使用）
* 環境變數：
  * `WHATSAPP_CLOUD_TOKEN`
  * `WHATSAPP_CLOUD_PHONE_NUMBER_ID`
  * `WHATSAPP_CLOUD_TO`（例如 `886912345678`，不含 `+`）
  * 選填：`WHATSAPP_CLOUD_TEMPLATE_NAME`、`WHATSAPP_CLOUD_TEMPLATE_LANG`
* **Meta 24 小時規則提醒**：
  Meta 官方 API 規定若「收件人過去 24 小時內沒有主動傳訊息給你的商業號碼」，直接發自由格式長文字會被擋（錯誤碼 `131047`），必須改送事先通過審核的 **Template 範本訊息**。
  * 本程式已內建自動處理：若在 24 小時視窗內會直接送出完整簡報；若遇到 `131047` 且有設 `WHATSAPP_CLOUD_TEMPLATE_NAME`，會自動改用範本發送摘要（並可附上 `PUBLIC_REPORT_URL`）。
  * 個人測試最簡單的用法：每天早上或盤中先隨意傳一句「hi」給你的測試號，或設定一個含 3 個變數（日期、一句話總結、建議連結）的 Utility Template。

### 方式 B：CallMeBot 個人免費 WhatsApp API（設定最快、免企業帳號）
* 適合個人快速測試與接收摘要推播（提醒：訊息會經過第三方免費服務轉發，**請勿在簡報中放入券商帳號、真實姓名或銀行資訊**）。
* 啟用方式：依 CallMeBot 說明將機器人電話加入通訊錄並傳送 `"I allow callmebot to send me messages"` 取得 `apikey`。
* 設定環境變數：
  * `WHATSAPP_CALLMEBOT_PHONE`（例：`+886912345678`）
  * `WHATSAPP_CALLMEBOT_APIKEY`
* 本程式會自動把長報告依段落優雅拆成多則短訊送出，避免被截斷。

### 方式 C：Twilio WhatsApp / 或同時搭配 Telegram・Discord・Email
* 也可在 `.env` 或 GitHub Secrets 同時設定 `TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID` 或 `DISCORD_WEBHOOK_URL`，當作長篇報告的備援視窗。

---

## 多模型 AI 設定（`.env` 或 GitHub Secrets）

設定 `LLM_PROVIDER`（預設 `auto`，會依序偵測有填 Key 的模型）：
* **Google Gemini**：設 `GEMINI_API_KEY`（預設模型 `gemini-2.5-flash`）
* **OpenAI / 相容介面（OpenRouter / Groq / DeepSeek）**：設 `OPENAI_API_KEY`（可選 `OPENAI_BASE_URL` 與 `OPENAI_MODEL`）
* **Anthropic Claude**：設 `ANTHROPIC_API_KEY`
* **本機 Ollama**：設 `LLM_PROVIDER=ollama` 與 `OLLAMA_MODEL=qwen2.5:14b`
* **不填任何 Key**：自動啟用內建的確定性量化規則摘要引擎（`rule_based`），依然能產出完整條列報告。

---

## 部署到 GitHub Actions 自動排程（免開電腦）

1. 將此專案推到你的 GitHub 私有（建議 Private）Repository。
2. 進入 GitHub Repo → **Settings → Secrets and variables → Actions**：
   * 在 **Secrets** 新增你選擇的 AI 金鑰（如 `GEMINI_API_KEY`）與 WhatsApp 憑證（如 `WHATSAPP_CALLMEBOT_PHONE` / `WHATSAPP_CALLMEBOT_APIKEY` 或 `WHATSAPP_CLOUD_*`）。
   * 如有需要可在 **Variables** 設定 `LLM_PROVIDER`、`GEMINI_MODEL`、`PUBLIC_REPORT_URL`。
3. Workflow 預設於**台灣時間週一至週五 15:25** 自動執行，也可到 **Actions → Taiwan Stock AI Daily Brief → Run workflow** 隨時手動測試。

---

## 免責聲明

本工具僅提供自動化資料彙整與投資研究輔助，所有評分與 AI 文字摘要皆不構成投資建議或獲利保證。使用者應獨立判斷並自行承擔交易風險。
