# LLM provider 調査メモ（2026-08-14）

このファイルは **2026-08-14 時点の調査メモ用の場所**です。現行 repository には、調査対象 URL、取得日時、API レスポンス、評価手順、結論を再検証できる一次資料が保存されていません。そのため、provider の品質、価格、利用可能性、互換性についての主張はここには残しません。

## 現行コードから確認できる範囲

`src/vigil/providers/registry.py` は OpenAI、Anthropic、Mistral、Ollama、NIM の completion/model-listing 経路を実装し、OpenRouter 互換の分岐も含みます。CLI `vigil setup` が選択肢として公開するのは OpenAI、Anthropic、Mistral、Ollama、NIM の 5 つです。

この事実は provider が利用可能、安定、安価、または特定モデルで互換であることを示しません。外部 API の情報は変化するため、新たな選定を行う場合は公式ドキュメント、契約条件、実際の sandbox 環境での最小試験を記録してください。
