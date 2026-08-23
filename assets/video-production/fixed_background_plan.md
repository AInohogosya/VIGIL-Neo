# 固定背景の設計

動画の背景は、抽象的な光景ではなく、VIGILの構造を簡略化した静的なアーキテクチャ図にする。画面を揺らしたりズームしたりせず、各章に対応した図を固定表示する。

最初の章では、Web、CUI、Telegram等の入口が共通のCoreへ入ることを示す。次の章では、Core内のtick、prompt、state、actの関係を示す。次の章では、actがExecutorを経由し、permission、tool access、sandbox ruleで確認されることを示す。最後の章では、Demesneにconfig、event log、SQLite memory、stateが保存されることと、Alphaの制限を注記する。

図中の矢印は実装上の処理経路を示すが、タスク完遂、自律性、外部サービスの稼働を意味する表現は入れない。背景は低コントラストのダークネイビーで、字幕を邪魔しない余白を残す。
