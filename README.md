# Thought Shelf · 写作素材库

把工作笔记和对话里值得继续想的片段留在本机。等想写东西的时候，凭一句模糊的印象把它们找回来。

## 为什么做这个工具

我想把自己对职业发展的思考写出来，也想借这些文章认识一些走过这条路的前辈和正在想相似问题的同行。以后主动约人聊一聊时，我希望能先递给对方一篇短文，让他看见我碰到了什么、试过什么，还有哪一步没想明白。

麻烦在于，最想问的问题常常出现在工作的半路。我可能在做工具时发现一个取舍，在听访谈时对其中一句话起疑，或者在几周后才意识到，之前的尝试回答了当时的一部分问题。等到有时间写东西，我只记得大意，已经想不起当时用了什么词。

所以我想把记录和选题分开。平时尽量少打断手上的事，有一个观察就留一个观察。想写的时候，再从积累里挑三五个值得展开的片段。写到自己真正理解的那一层，剩下的问题也可以成为一次交流的开头。

## 跑一次完整流程

需要 Python 3.12+ 和带 FTS5 的 SQLite。代码只用标准库。示例为虚构场景。请把本机配置、私人笔记和数据库放在代码目录外。

在仓库根目录运行以下命令。先在上一级建立 `notes` 目录，并将下面一行保存为 `../notes/garden.md`。

> 我发现花盆里有积水，换了大盆之后，为什么根反而更容易烂？

将配置保存为 `../settings.json`。相对路径从运行命令的目录解析，长期运行时建议改成绝对路径。

```json
{"root":"../notes","db":"../.shelf/materials.sqlite"}
```

```sh
python -X utf8 -m shelf --config ../settings.json scan
python -X utf8 -m shelf --config ../settings.json queue --limit 5
```

从候选中摘出可独立使用的片段。把下面的 `key` 换成实际值，保存到 `../review.json`。同一段可以摘多条，一次提交。明确略过的片段才放进 `skip`。

```json
{
  "cards": [{
    "key": "替换为候选编号",
    "quote": "换了大盆之后，为什么根反而更容易烂？",
    "title": "空间多了，根为什么反而烂了",
    "context": "给植物换盆后发现积水。",
    "thought": "换盆与积水有没有关系？",
    "origin": "个人观察",
    "stage": "疑问",
    "purpose": "主题线索",
    "focus": "盆栽换盆后排水不良和根部腐烂"
  }],
  "skip": []
}
```

```sh
python -X utf8 -m shelf --config ../settings.json review ../review.json
python -X utf8 -m shelf --config ../settings.json search "换盆"
python -X utf8 -m shelf --config ../settings.json show 1
python -X utf8 -m shelf --config ../settings.json status
```

以上步骤全程离线。也可以让能读写本地文件的助手按[收集与推荐流程](docs/workflow.md)完成整理和筛选。命令行本身负责扫描、摘录校验、保存和查找。

## 用另一种说法查找

如需语义检索，先在运行环境中设置 `SILICONFLOW_API_KEY`，或将配置的 `env_file` 指向仓库外的私有文件，格式为一行 `SILICONFLOW_API_KEY=…`。下面三个命令会调用硅基流动 API，可能产生费用。

```sh
python -X utf8 -m shelf --config ../settings.json demo
python -X utf8 -m shelf --config ../settings.json sync --limit 20
python -X utf8 -m shelf --config ../settings.json search --focus "大雨后容器里全是水，植物会不会死掉"
```

- `demo` 仅用四句固定的虚构样例测试服务，不打开数据库。
- `sync` 只向 Qwen3-Embedding-8B 提交卡片中显式填写的 `focus`，每句最多 100 字。按文本缓存 1024 维向量。留空的条目只做本地文字检索。
- `search` 的位置参数只用于本地查询。只有 `--focus` 后面的短句用于生成查询向量。请先自行核对脱敏结果。程序会拦截常见的链接、邮箱和凭据格式，不能自动识别所有人名、组织或商业秘密。
- 本地用 SQLite FTS5 对中文相邻双字和英文单词做 BM25 排序，再结合原文精确命中与向量余弦相似度，通过倒数排名融合返回候选。相似度只提供查阅线索。向量服务不可用时看 `warnings`，仍可用已有文字索引。

## 数据和边界

原始材料留在原处。候选文本、来源位置、卡片和向量存入本机明文 SQLite，请选用有访问控制的私人目录。审阅后移除候选正文，保留去重标识。原文变化后查证以摘录与实际来源为准。发布前另行检查内容。

扫描默认处理 UTF-8 Markdown、纯文本、Org 和 reStructuredText。可按需接入本地 Codex 会话。默认略过隐藏目录、常见依赖和缓存以及大于 600,000 字节的笔记。大范围扫描前先设置排除路径。项目不含个人数据库、账号配置或定时任务。

```sh
python -X utf8 -m unittest discover -s tests -v
```
