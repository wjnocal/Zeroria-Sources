# Zeroria Sources

Zeroria 的小说书源和漫画源仓库。网站调整搜索地址、目录结构、正文选择器、网页布局或请求间隔后，维护者可以单独发布规则。支持本协议的客户端只需获取变更的文件。

- [小说索引](index.json) · [小说规则](novels) · [小说索引签名](index.sig) · [验签公钥](public.pem)
- [跨平台接入协议](docs/protocol.md) · [索引格式](schema/index.schema.json) · [单源格式](schema/novel.schema.json)
- [Android 客户端](https://github.com/wjnocal/Zeroria-Android) · [浏览器类型测试样本](tests/browser-profile.json)

首批目录由 Zeroria Android 4.223 的 32 项内置配置导出。其中 31 个普通小说源按客户端能力更新，番茄使用固定的内置适配器。漫画目录单独维护。账号、令牌、漫画图片、下载文件和用户数据均不随仓库分发。

## 漫画源热更新

[三端协议与验收](docs/comics-v1.md) · [索引格式](schema/comic-index.schema.json) · [规则格式](schema/comic-rule.schema.json) · [发布工具](tools/comics.py)

[漫画索引](comics/v1/index.json) · [签名](comics/v1/index.sig) · [按摘要存放的规则](comics/v1/rules)

在 Android 4.250 打开「漫画书架 → ⋯ → 漫画源管理 → 漫画源更新与导入 → 检查官方更新」。首次添加时，核对域名并勾选需要的来源，点「应用更新」。自动检查和自动安装默认关闭。

| 首批多作品来源 | 规则版本 | 可用范围 |
| --- | --- | --- |
| 动漫啦 | 1 | 书名搜索、作品详情、目录和在线阅读。部分作品缺少可读章节。 |
| 飞翔漫画 | 2 | 搜索首页、作品详情、目录和在线阅读。搜索翻页依赖站点动态编号。 |

两条规则均不提供离线下载。站点的可访问性及可读章节可能变化。仅访问有权阅读的内容，来源与参考见 [NOTICE](NOTICE)。

本地导入与官方目录是独立来源。同名规则不会接管已有收藏和进度，请保留原来源。若 VPN 的 Fake-IP 模式导致官方源提示「域名指向非公网地址」，可为应用改用直连或真实 DNS。4.250 的虚拟地址兼容选项仅适用于手动导入的本地规则。

漫画目录为 `comics/v1/`，与根目录的小说索引各自计数。内置原生来源的登录、解析器和新协议仍随客户端更新。

### 本地验证

需要 Python 3.9 及以上和 OpenSSL。以下命令在仓库根目录执行，不连接外站，也不需要正式私钥。示例输出路径必须尚不存在。

```sh
python3 tools/comics.py verify
python3 -m unittest discover -s tests -v
python3 tests/comic_vectors.py ../comic-test-vectors
python3 tools/comics.py --root ../comic-test-vectors/v2 verify --base ../comic-test-vectors/v1
```

最后两条用于跨端联调。生成器使用临时测试密钥和保留的 `.example` 域名，提供三批签名目录、导入包、模拟响应和预期结果。测试私钥在运行结束时销毁。请勿发布测试目录、复制测试公钥到正式客户端或将样例当成可用站点。

### 维护和签名

1. 在仓库外的独立输入目录放置审核过的多作品来源，每个文件命名为 `<id>.json`。只需提供有变化的来源。仅支持声明式 `jsonV1` 和 `htmlV1`，确认有权分发，逐站核对搜索、详情、章节与图片域名。避免写入任何用户数据或凭据。
2. 先预览差异。已发布规则的原始字节改变时须提高 `version`。保持作品和章节 ID 的取值方式稳定。修复错误时也应以更高版本重新发布。未列出的来源原样保留。域名或权限扩大须经用户确认。
3. 核对 [SPKI 指纹](docs/comics-v1.md#验签与加载) 和预览结果后，在可信环境中签名。私钥放在仓库和输入目录之外，限制为仅所有者可读。下方路径均为占位示例。工具不执行 Git 或联网操作。

```sh
python3 tools/comics.py preview --input ../reviewed-comics --output ../comic-preview.json
python3 tools/comics.py build --input ../reviewed-comics --key /path/outside/repo/sources-private.pem --output ../comic-candidate
python3 tools/comics.py --root ../comic-candidate verify --base .
cmp ../comic-preview.json ../comic-candidate/comics/v1/index.json
```

生成器会先验签已发布目录，再合并新规则、递增漫画批次、签名并复核。候选目录包含验签用的公钥副本和完整的 `comics/v1/`。最终审核时应将候选目录的整个 `comics/v1/` 作为一组替换，不能混入过期文件、改写原始字节或替换根公钥。合入前使用旧版可信仓库作为 `verify --base` 的基准。CI 只校验，不持有签名密钥。

若需单文件离线导入或 HTTPS 订阅，可用下列命令将完整目录导出为 `signedComics`。官方更新读取签名索引和分开的规则文件。用户订阅读取单文件包，两者的信任记录独立。包体编码后超过 2 MiB 时导出会停止。

```sh
python3 tools/comics.py --root ../comic-candidate export --output ../comic-subscription.json
```

## 小说书源的使用与维护

### 在客户端使用

支持应用内更新的 Android 版本可在小说书源管理页检查更新。旧版需要先升级到支持此协议的客户端。首次启动和无网络时可以使用内置规则。规则发布并不保证目标网站始终可访问。

同一个索引可以同时包含不同能力级别的规则。API 2 新增可选字段 `rule.browserProfile`，站点会按浏览器类型返回不同页面时，可选择手机版 `mobile` 或电脑版 `desktop`。仅支持 API 1 的客户端保留这些站点上次可用的规则，仍可更新其他兼容书源。

iOS 与 HarmonyOS 的接入方可使用相同的索引、稳定 ID、版本和验签公钥。是否已实现更新入口取决于各客户端的版本。详见[接入协议与验收清单](docs/protocol.md)。

### 第 5 批新增小说书源

本批新增 6 个 API 1 书源，目录共 38 项。新源默认不勾选，更新后请在书源管理中按需选择。使用链接时，把作品详情页或目录页的完整网址粘贴到「在线搜书」输入框。

| 来源 | 使用方式 | 使用限制 |
| --- | --- | --- |
| [笔趣阁 345](novels/biquge345.json) | 书名搜索或详情页链接 | 搜索请求间隔至少 40 秒 |
| [轻之文库](novels/linovel.json) | 作品链接 | 仅限公开章节 |
| [轻小说百科](novels/lnovel.json) | 作品详情页链接 | 仅限公开网页 |
| [小説家になろう](novels/syosetu.json) | 作品链接 | 日文普通分区，需有多章目录 |
| [天涯书库](novels/tianyabooks.json) | 目录页链接 | 需有文字正文 |
| [同人社](novels/tongrenshe.json) | 作品详情页链接 | 暂不支持站内搜索 |

后 5 个来源仅支持链接。小説家になろう、天涯书库和同人社在部分网络上可能超时、断连或拒绝访问。实测范围为公开样本，无法保证每部作品的章节都可访问。

### 为三端准备离线规则

先核对客户端内置公钥的 SPKI DER 指纹，再在受信任的仓库副本中运行 [导出工具](tools/export_bundle.py)。目标目录应为新目录。

```sh
python3 tools/export_bundle.py ../zeroria-offline
```

工具默认支持规则 API 1 和 2。面向仅支持 API 1 的客户端构建时使用 `python3 tools/export_bundle.py --max-api 1 ../zeroria-offline-v1`。若当前目录中有更高能力要求，导出会在创建目录前停止。请改用该客户端上次验证过的完整离线包，不要改写索引或删减规则。

工具验签并复核 32 条初始规则及后续新增项的摘要。输出包含原始索引 `source_versions.json`、原始签名 `source_versions.sig` 和按索引顺序汇总的 `online_sources.json`。第三个文件只供构建内置资源使用，客户端在线更新仍按单源文件的原始字节校验。工具会显示公钥指纹，不会向任何项目写入公钥。遇到不支持的规则能力级别时会停止导出。

### 贡献一条规则

1. 在 `novels/` 下修改站点对应的 JSON。文件名必须等于 `rule.id` 加 `.json`。不要更换已发布的 ID。用户可能以它保存书籍来源和选择偏好。
2. 修改后将文件顶层 `version` 加一。新增源从 1 开始，按所需能力选择最低的 `api`。首次使用 `rule.browserProfile` 时设为 2。普通规则可继续使用 1，已发布的 API 2 规则不得降级。新增站点使用 HTTPS。不再维护的站点把 `rule.enabled` 设为 `false` 并更新版本，保留原 ID。
3. 用无账号的公开样本核对搜索、书籍详情、目录、首章和翻页。若网站要求登录、验证或特定网络，请在说明里标明。不要提交凭证、会话、私人网址、小说正文或可执行代码。
4. 提交只包含待审核改动的 PR。索引由工具生成，贡献者无需签名私钥。CI 会使用基准分支的工具检查格式和版本，并在任务摘要中显示预期索引差异。

新能力需先更新发布工具和验证流程，再单独提交使用新能力的规则，以便基准分支工具能识别新字段。维护者需在合入主分支前确认来源、许可、网站访问约束、模板安全及跨端兼容性。仅合入已完成签名的目录，避免在主分支留下未签名的中间状态。

### 本地验证与发布

需要 Python 3.9 或更新版本和 OpenSSL。Python 工具只使用标准库。首次使用时，请从可信渠道核对公钥。验证已发布的目录及运行离线回归测试可执行以下命令。

```sh
python3 tools/catalog.py verify
python3 -m unittest discover -s tests -v
```

维护者应在受信任的本地副本中审核并应用规则改动。请先将当前已签名的 `index.json` 保存到仓库外，再运行生成和签名步骤。签名密钥应保存在仓库外，限制文件读取权限，并独立备份。不要将其交给第三方工作流或上传到 GitHub。

```sh
python3 tools/catalog.py build
python3 tools/catalog.py sign --key /path/outside/repo/sources-private.pem
python3 tools/catalog.py verify --base /path/outside/repo/previous-index.json
python3 -m unittest discover -s tests -v
```

`build` 会自动重算文件摘要，保留已有顺序，在末尾按 ID 排列新源。有内容变化时会增加索引的 `revision`。也可以通过 `--revision N` 指定更高的批次号。相同版本下的字节变动、降级、移除 ID 或修改番茄保留项都会导致生成失败。发布前把变动的 `novels/*.json`、`index.json` 和 `index.sig` 放在同一个提交中，原子发布到本仓库的 `main`。发布检查会验证签名、文件摘要及版本前进关系。

如果某条规则有误，请将上一版可用内容复制回来，保持已发布的最高 `api`，使用更高的规则版本和索引批次重新签名发布。直接回退已发布的版本号会被客户端拒绝。

### 上游变更跟踪

[Review upstream changes](.github/workflows/upstream.yml) 每周一 UTC 03:17 运行，也可在 Actions 中手动触发。两个任务独立比较各自的审核基准与上游 `main`，其中一个失败时另一个仍会生成摘要。

| 上游 | 审核基准 | 检查内容 |
| --- | --- | --- |
| freeok/so-novel | [88de8b6](https://github.com/freeok/so-novel/tree/88de8b63d350c53f47a6f26f6af98a8c8304caa7/bundle/rules) | JSON 规则的新增、移除和字段变更，以及涉及的 Java 文件 |
| guohuiyuan/go-novel-dl | [262264c](https://github.com/guohuiyuan/go-novel-dl/tree/262264c7c66938aa682c656f0ea779a6e8dba53b/internal/site) | 注册站点、注册域名、默认列表和 `internal/site/` 内适配器、共享代码、资源及测试的变更 |

本地也可以对含审核基准至目标提交历史的 Git 副本生成报告。工具读取 `HEAD`，不读取工作区未提交的改动。

```sh
python3 tools/upstream.py /path/to/so-novel
python3 tools/upstream_go.py /path/to/go-novel-dl
```

go-novel-dl 按 `NewDefaultRegistry` 的静态注册语句和 `defaultAvailableSiteKeys` 的字面列表统计，忽略注释中的停用站点。若基准缺失或不在当前历史中、格式变化导致解析失败、站点 ID 重复或默认列表引用未注册站点，任务会报错，请人工核查。注册仅表示上游收录，不能代替搜索、目录、正文和完整性实测。

工作流仅有读取权限，不运行上游程序，不访问小说网站，不自动导入、签名或发布规则。审核变更并复测受影响的适配器后，再更新对应检查工具（[so-novel](tools/upstream.py) 或 [go-novel-dl](tools/upstream_go.py)）中的 `BASE` 和上表基准。

## 许可与来源

遵循 [AGPL-3.0-only](LICENSE)。来源、适配记录和第三方项目见 [NOTICE](NOTICE)。请按网站使用条款与适用法律访问有权阅读的内容。
