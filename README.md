# am-sync

把 Apple Music「喜爱歌曲」中指定的连续区间同步到网易云音乐「我喜欢的音乐」。适合在 macOS 终端使用，也可以交给有本机命令行权限的 Agent。只添加红心，不取消喜欢，不上传音频。

Music 通过 Apple Events 逐条读取，网易云通过 HTTPS 查询和写入。无需 Computer Use、MeloX、浏览器插件或常驻服务器。首次登录需用户在独立的网易云官方网页窗口扫码。

## 环境

- macOS，已登录并同步的「音乐」App
- Python 3.9+，系统 curl 和 osascript，Swift 工具链及 AppKit、WebKit
- 不需要安装 Python 第三方包。首次访问 Music 时请允许系统自动化授权。

## 快速上手

在仓库目录运行以下命令。示例曲名要换成自己列表里按当前顺序出现的起点和终点。

```sh
mkdir -p ../my-batch
python3 sync.py scan '第一首完整曲名' '最后一首完整曲名' ../my-batch/source.json --limit 80
python3 sync.py plan ../my-batch/source.json ../my-batch/plan.json --quota 10
```

scan 包含首尾，从播放列表开头最多读 80 条，硬上限 100。通过 --playlist 指定其他语言的列表名。按 Music 脚本顺序定位，忽略大小写、全半角和结尾的括号 feat. 署名。存在同名版本时请提供完整标题，核对返回的序号和文件中的艺人。遇到区间内未喜爱的条目、起点重复或找不到边界会停止。失败时旧文件可能仍在，务必检查退出码。

plan 使用 Cloud Search，每首独立保存。重复运行同一条 plan 命令，直到 pending 为 0。默认每次最多搜索 5 首，查询间隔 2 秒。出现 405 或网络错误会停止，请等待服务恢复再继续。每批使用独立目录，续跑时保留源快照。查曲只向网易云发送搜索词，不上传整个资料库。

### 登录和核对

```sh
python3 sync.py web-login
python3 sync.py whoami
```

在弹出的独立窗口点击登录，用手机网易云音乐扫码确认。窗口使用临时 WebKit 数据存储，不访问现有浏览器配置。成功后用 whoami 核对数字账号 ID。另有 login 命令生成临时二维码，服务端可能拒绝并返回 8821，此时使用 web-login。

```sh
PLAN=../my-batch/plan.json
ACCOUNT=123456789  # 替换为刚刚确认的账号
python3 sync.py reconcile "$PLAN" --uid "$ACCOUNT"
python3 sync.py check "$PLAN" --uid "$ACCOUNT"
```

reconcile 按候选 ID 分批查询红心，将已有的同曲版本标记为 existing，避免重复添加单曲版和专辑版。请检查计划中的 source、match、candidates 和 status。check 只读，输出计划摘要 sha256 和待添加 ID 列表 missing_before。

| 状态 | 含义 | apply 行为 |
| --- | --- | --- |
| pending | 尚未完成搜索 | 拒绝整批写入 |
| review | 未匹配或存在版本歧义 | 跳过 |
| existing | 已有同曲收藏 | 只核对红心，若已移除则停止 |
| matched | 唯一匹配或同专辑优先 | 校验歌曲详情，仅补缺失红心 |

自动匹配检查曲名、艺人和两秒内的时长差。不同语言、合作署名和现场版可能产生误差。reconcile 对已喜欢版本的识别会忽略 feat. 后缀，不能保证音频完全相同。请特别复核混音、现场、翻唱及同名版本。

### 执行和验收

仅在确认写入范围、账号和候选后执行。把下面的占位符换成 check 返回的摘要。

```sh
python3 sync.py apply "$PLAN" --uid "$ACCOUNT" --confirm-sha256 '替换为完整摘要'
python3 sync.py check "$PLAN" --uid "$ACCOUNT"
```

按源列表从后往前处理。每次写入前复查，添加后等待两秒再回读。若写入超时或回读失败，先重新 check。验收时同时报告 review 数和 missing_before，后者为空仅说明已选目标全部有红心。已有收藏不会重新排序。摘要只确认计划内容未变，不能代替用户授权。

## 跨语言和断点复核

可在 sync.py 旁新建本地 aliases.json，例如

```json
{"源艺人|源曲名":["目标曲名","目标主艺人"]}
```

也可传入 --seed 文件，例如 {"1":123456} 表示第 1 首对应候选 ID 123456。--quota 0 只查种子详情。以上均只处理 pending 行。修改别名后，先将相关行改回 pending，再执行 plan、reconcile 和 check。没有可靠匹配时保留 review，勿以相似曲目替代。

## 本机数据和测试

会话以明文 Cookie 保存在 ~/Library/Application Support/am-sync/session.cookies，目录权限 0700，文件权限 0600。相同用户权限的程序可读取，请仅交给可信 Agent。可用 AM_SYNC_HOME 指定隔离目录。python3 sync.py forget 删除本地会话，不撤销服务端授权。不要上传二维码、会话、计划或日志。

运行 python3 -B -m unittest -q 可离线测试。测试中的 verified 为模拟事件。使用非官方网易云接口，接口可能变化。本项目与 Apple、网易云音乐无隶属关系。
