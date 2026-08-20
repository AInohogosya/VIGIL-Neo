# リリースガイド

このリポジトリには、パッケージ公開・署名・GitHub Release 作成を自動化する設定が確認できません。したがって、以下は「安全なリリースを保証する CI 手順」ではなく、maintainer が手動で確認すべき最低項目です。

## リリース前

| 確認 | 方法 |
|---|---|
| 作業ツリー | `git status --short`。意図しない変更を含めない |
| version | `pyproject.toml` の `project.version` と `src/vigil/__init__.py` を確認 |
| CLI | 仮想環境で `vigil --help` と `vigil --version` を確認 |
| テスト | `python -m pytest -q` を実行し、失敗があれば release note に明記するか修正する |
| 静的検査 | 依存関係が導入済みなら `ruff check src tests` と `mypy src` を実行 |
| 変更履歴 | `CHANGELOG.md` を更新し、既知の制限・breaking change を隠さない |
| 秘密情報 | commit、log、archive に key・token・実ユーザーデータが含まれないことを確認 |

## tag と公開

公開先・配布方式・権限はこの repository から確定できません。少なくとも version と変更内容が確定し、上記の結果を記録してから、組織で合意した手順に従って tag・artifact・release note を作成してください。

```bash
git tag -a v<version> -m 'VIGIL <version>'
git push origin v<version>
```

これは Git tag を作るだけです。PyPI publish、署名、バイナリ作成、GitHub Release 作成、利用者への配布は行いません。
