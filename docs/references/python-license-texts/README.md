# 便携包 Python 许可正文来源

以下是 `uv.lock` 指定、Windows 便携包使用的三个 wheel。已核 wheel 文件名、大小、SHA-256 和发行元数据；三个 wheel 的文件清单均不含 LICENSE、COPYING 或 NOTICE。这里保存对应官方源码固定提交的许可正文，不是从该 wheel 提取，也不声称 wheel 已有可复现构建证明。

| 包及实际核对的锁定 wheel | 对应的上游正文 | 正文 SHA-256 |
|---|---|---|
| [CTranslate2 4.8.2](https://pypi.org/project/ctranslate2/4.8.2/) · `ctranslate2-4.8.2-cp313-cp313-win_amd64.whl` | [MIT LICENSE](https://github.com/OpenNMT/CTranslate2/blob/d44d2d069eb88c7b7804da864c10c201501cb4a9/LICENSE) | `54aa79d9fe3c09e67a16dcd95b9e88676405a6ec174efda31036983cf7672ecb` |
| [FlatBuffers 25.12.19](https://pypi.org/project/flatbuffers/25.12.19/) · `flatbuffers-25.12.19-py2.py3-none-any.whl` | [Apache-2.0 LICENSE](https://github.com/google/flatbuffers/blob/7e163021e59cca4f8e1e35a7c828b5c6b7915953/LICENSE) | `cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30` |
| [Tokenizers 0.23.2](https://pypi.org/project/tokenizers/0.23.2/) · `tokenizers-0.23.2-cp310-abi3-win_amd64.whl` | [Apache-2.0 LICENSE](https://github.com/huggingface/tokenizers/blob/88a4498ad4ea1a9487b0a9b0ff881383fd5a06a3/LICENSE)，与同版本官方 sdist 的正文同字节 | `c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4` |

原包已有许可正文时优先使用原件。仅这三个精确版本缺少原件时，收集器才复制仓库内固定文本；构建不联网，装了其他版本则不会沿用。复制了正文不等于分发批准。CTranslate2 Windows wheel 自带的 `cudnn64_9.dll`、`libiomp5md.dll` 仍在分发缺口中单列。
