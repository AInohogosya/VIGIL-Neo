# 事実ベース動画の確認記録

READMEとdocs/architecture.mdでは、VIGILを単一のローカルPythonプロセスとして説明している。Demesne以下に設定、イベントログ、SQLiteメモリ、状態を保存し、coreがtick、LLM prompt、状態量、act処理を調整する構成である。

実行経路については、LLM出力をExecutorが許可モード、ツール有効化、sandbox規則の確認後に処理する。WebとCUI、およびTelegram等のアダプターがコードに存在するが、文書上、全チャネルを実環境で検証した記録はない。

制限事項として、sandboxはコンテナやVMではなく、ネットワーク制限もOSレベルの遮断ではない。CLIのloopは端末プロセスに属し、常駐運用・タスク完遂・応答品質・外部サービス可用性は保証されない。

主要テストとして test_core.py、test_executor.py、test_memory.py、test_web.py、test_gateway.py、test_sleep_system.py を実行し、159件がpassした。これはテスト対象の挙動を示すものであり、実環境の全チャネルや運用保証を意味しない。

動画は具体的なUI画面を使わず、抽象的な背景に、実装上の構成・実行前確認・外部チャネルの扱い・Alpha制限を短い字幕とナレーションで表示する。
