# Barbour 图片流水线

参数只改 `image_session.py`。不知道该跑哪一步时，运行 `status.py`。

```
准备 repulibcation/codes.xlsx
        │
step1_prepare.py        下载 → 防指纹 → 入长期库 → 选图 → 人物/细节分类
        │
  ✋ 剔除 classify/person 里不适合换脸的图（还想用的移到 classify/detail）
        │
step2_faceswap.py       加 _front_ 关键字 → 上传 R2 → 换脸（只跑一轮）→ 质量对比
  （FACESWAP_BATCH="men" 跑一次，"women" 再跑一次）
        │
  ✋ 检查换脸效果（效果差的移到 linkfox_bad；linkfox_bad 里的图算已处理，重跑 step2 不会重换，别删）
        │
step3_cutout_split.py   细节图按抠图难易拆成 detail / detail_difficult
        │
  ✋ 复核两个目录，判断错的互相移动
  ✋ 把平铺图从 classify/detail 挑到 classify/平铺
        │
step4_finalize_html.py  抠图（detail / 平铺 / 换脸图）→ 平铺图改名 _details
                        → 汇总 → 按优先级改名 __N → HTML → 渲染 → 裁边
        │
step5_video.py          linkfox_processed/{code}__N → 主图视频 → document/video/
        │
publish_generate_excel.py（发布 Excel，不属于图片流程）
```

运行方式（项目根目录下）：

```
python brands/barbour/pipeline/image/status.py
python brands/barbour/pipeline/image/step1_prepare.py
...
```

## 每一步的准备工作和用到的图片目录

下文 `repub` = `D:\TB\Products\barbour\repulibcation`，`长期库` = `D:\TB\Products\barbour\images\image_download`。

### step1_prepare：下载 → 选图 → 人物/细节分类

跑之前：
1. `repub\codes.xlsx` 放好本批次编码（第一列编码，第一行表头）。通常由 `publish_generate_excel.py` 步骤 2 自动写入。
2. 清空上一批残留：`images_selected\`、`classify\person\`、`classify\detail\`。
   classify 里有图时 step1 会主动停止（防止重复分类），不清空就把 `RUN_CLASSIFY` 设为 False。
3. 要下载新图：`RUN_DOWNLOAD = True`，并确认共享盘 `barbour\publication\barbour\product_links.txt` 是最新的。
   只用长期库已有的图就保持 False。

图片流向：
- 下载：官网 → `images\image_download_raw\` → 防指纹 → `images\image_download_processed\` → 按编码归档到 `长期库\<编码>\`。
  两个中转目录每次运行都清空。下载的是 product_links.txt 里的全部链接（编码取自链接末尾），不只本批次。
  长期库里该编码文件夹已有图片就跳过（`FORCE_REDOWNLOAD = True` 强制重下）；只看有没有图，不看全不全。
- 选图：按 `codes.xlsx` 从长期库复制到 `images_selected\`，缺图编码写入 `repub\missing_codes.txt`。
- 分类：`images_selected\` → `classify\person\`（人物）+ `classify\detail\`（细节）。

跑完后人工：翻看 `classify\person\`，不适合换脸但还想用的移到 `classify\detail\`，不要的直接删。

### step2_faceswap：加关键字 → 上传 R2 → 换脸（只跑一轮）→ 质量对比

跑之前：
1. step1 的人工剔除已完成。
2. `FACESWAP_BATCH` 设为 `"men"` 或 `"women"`，两批各跑一次（M 开头男款，L 开头女款）。
3. 环境变量 `R2_ACCESS_KEY_ID` / `R2_SECRET_ACCESS_KEY` 已设置（设置后需重开终端）；
   LinkFox API Key 从 `ops/linkfox/_session_config.py` 读取。
4. LinkFox 点数够用：每张 20 点，开跑前会打印预计点数。
5. 换新批次前清空上一批的 `linkfox_output\` 和 `linkfox_bad\`：这两个目录里的图都算已处理。

图片流向：
- `classify\person\` 原地改名为 `{code}_front_{n}`，`_front_1/2/3` 上传 R2。
- 换脸结果 → `linkfox_output\`；质量对比不合格的 → `linkfox_bad\`。
- 本批未完成编码 → `repub\faceswap_codes_{批次}.xlsx`。

不重跑效果差的图：同一张图重换结果一样，只浪费点数。重跑 step2 只补接口失败没生成出来的图。
效果差的图要留在 `linkfox_bad\`，**不要删**，删了下次会被当成没换过而重换。

跑完后人工：检查 `linkfox_output\` 换脸效果，差的移到 `linkfox_bad\`。

### step3_cutout_split：细节图按抠图难易拆分

跑之前：男女两批换脸都跑完，无其他准备。

图片流向：`classify\detail\` 中难抠的移到 `classify\detail_difficult\`，好抠的留下（阈值 `CUTOUT_HARD_THRESHOLD`）。

跑完后人工：
1. 复核两个目录，判断错的互相移动（日志列出的接近阈值的图重点看）。
2. 把平铺图从 `classify\detail\` 挑到 `classify\平铺\`，文件名保持 `{code}_{数字}`。

### step4_finalize_html：抠图 → 汇总 → 改名 → HTML → 渲染

跑之前：
1. 清空 `repub\linkfox_processed\`：里面已有 `{code}__N` 改名文件时，抠图类子步骤会拒绝执行。
2. 核对 `RUN_TAG_DETAILS`：挑了平铺图就设为 False（否则 detail 里每款第一张会先被改名为 `_details`，
   又被平铺图的 `_details` 覆盖，白白浪费一张）；没挑平铺图才打开。
3. `D:\TB\Products\barbour\document\TXT\` 里要有本批次编码的 TXT（HTML 文案来源），缺 TXT 的编码生成不出 HTML。
4. 要调整首页/详情页选图顺序，先改 `ops/image_rename/image_priority_config.py` 的 barbour 段。

图片流向（全部汇总到 `linkfox_processed\`）：

| 子步骤 | 读取 | 处理 |
|---|---|---|
| 2 换脸图 | `linkfox_output\` | 抠图白底正方形 |
| 3 细节图 | `classify\detail\` | 抠图白底正方形 |
| 4 平铺图 | `classify\平铺\` | 抠图后每款编号最小的一张改名为 `{code}_details` |
| 5 难抠图 | `classify\detail_difficult\` | 原样复制 |
| 6 改名 | `linkfox_processed\` | 按优先级改名 `{code}__1/__2/…` |
| 7 合并 | `linkfox_processed\` | 宽图 → `image_merged\` |
| 8 HTML | `linkfox_processed\` + TXT + `codes.xlsx` | → `html\description`、`html\first_page` |
| 9 渲染 | `html\` | → `html_image\` → 裁边 → **`html_cutter\{description,first_page}\`**（最终产出） |

跑完后：运行 `publish_generate_excel.py` 生成发布 Excel。

### 换新批次时要清空的目录

`images_selected`、`classify\person`、`classify\detail`、`classify\detail_difficult`、`classify\平铺`、
`linkfox_output`、`linkfox_bad`、`linkfox_processed`。**不要清空长期库**（`images\image_download`），它跨批次复用。

## 目录流转（都在 repulibcation/ 下）

| 目录 | 谁写入 | 谁读取 |
|---|---|---|
| `codes.xlsx` | 人工 | step1 选图、step4 HTML |
| `images_selected/` | step1 | step1 分类 |
| `classify/person/` | step1 | step2 |
| `classify/detail/` | step1 / step3 | step4 抠图 |
| `classify/detail_difficult/` | step3 | step4 原样复制 |
| `classify/平铺/` | 人工（step3 后从 detail 挑） | step4 抠图（原图不改名） |
| `linkfox_output/` | step2 | step4 抠图 |
| `linkfox_bad/` | step2 质量对比 / 人工 | — |
| `faceswap_codes_{批次}.xlsx` | step2（未完成编码） | step2 |
| `linkfox_processed/` | step4 | step4 改名、HTML |
| `html_cutter/{description,first_page}/` | step4 | 最终产出 |

## 常见情况

- **只跑某几个子步骤**：step1 有 `RUN_DOWNLOAD / RUN_SELECT / RUN_CLASSIFY`；step4 有 9 个
  子步骤开关 `RUN_TAG_DETAILS ~ RUN_RENDER`，不需要的设为 False。step4 开头会打印本次勾选了哪些。
- **平铺图排第 2 位**：每款挑一张或几张平铺图放进 `classify/平铺`（文件名保持 `{code}_{数字}`）。
  step4 子步骤 4 抠图后，把每款编号最小的一张输出图改名为 `linkfox_processed/{code}_details.jpg`，
  同款其余平铺图保持原名，排在优先级图之后。没挑平铺图的编码没有 `_details`，细节图排在换脸图之后；
  想让它们也自动选一张，就打开子步骤 1 `RUN_TAG_DETAILS`。
  `ops/image_rename/run_rename_flat_and_cutout_details.py` 是这一步的独立旧版，走流水线时不用再跑它。
- **step4 提示 linkfox_processed 已改名为 __N**：改名后不能再往里加图；要重新抠图就先清空该目录。
- **调整首页 / 详情页选哪张图**：改 `ops/image_rename/image_priority_config.py` 的 barbour 段，
  然后清空 `linkfox_processed` 重跑 step4（改名只能在未改名的文件上做）。
- **换脸扣点**：每张 20 点；step2 开始前会打印预计点数。只换一轮、不自动重试（同一张图重换结果一样），
  重跑 step2 只补接口失败没生成出来的图。
- **别的品牌**：ops/ 下的换脸、上传、抠图脚本保持通用，本目录只是 Barbour 的编排层，
  其他品牌可以照这个结构建自己的 `pipeline/image/`。
