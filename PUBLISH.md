# 发布到 AstrBot 插件市场

AstrBot 的插件市场用 GitHub 托管代码，投稿走 AstrBot Cloud。
官方流程：[发布插件到插件市场](https://github.com/astrbotdevs/astrbot-docs/blob/b19f604b380e7a9f2545a668aa1d3aa0168ee4d9/zh/dev/star/plugin-publish.md)

---

## 第一步：建 GitHub 仓库并推送

准备一个 repo，名字建议和插件同名：`astrbot_plugin_seele`。

```bash
# 在解压后的 astrbot_plugin_seele 目录里执行
git init
git add .
git commit -m "seele 1.0.0: 语言与内驱力引擎"
git branch -M main
git remote add origin https://github.com/dogod-dot/seele.git
git push -u origin main
```

**注意**：仓库根目录就是插件根目录，`metadata.yaml` 必须在最外层。
不要提交 `data/`（`.gitignore` 已排除）。

---

## 第二步：去 AstrBot Cloud 提交

1. 打开 <https://cloud.astrbot.app/>
2. 用账号登录（没有就注册）
3. 点右下角 `+` → 填写：
   - **名称**：Seele · 语言与内驱力引擎
   - **简介**：让她说人话、会看场合损人、还会自己攒念头主动开口
   - **分类**：建议「对话增强」或「人格」
   - **作者**：狗魔番茄酱
   - **仓库地址**：`https://github.com/dogod-dot/seele`
4. 点 **提交到 GitHub**
5. 会跳到 AstrBot 仓库的 Issue 页面，确认信息后 **Create**
6. 等维护者审核（通常几天）

---

## 第三步：审核通过后

市场里能搜到之后，用户可以直接在 AstrBot 后台一键安装。

---

## 提交前自检清单

- [x] `metadata.yaml` 字段齐（name / display_name / short_desc / desc / version / author / repo / astrbot_version / tags）
- [x] `_conf_schema.json` 合法 JSON
- [x] 所有 `.py` 能编译
- [x] 引擎自测 71/71 通过（`python tests/test_engine.py`）
- [x] 用一个陌生人格（便利店夜班女生）跑通了改写和深念头
- [x] 不含成人内容
- [x] 不含语音合成
- [x] 不写死任何角色设定
- [x] 任何异常都降级，不断对话
- [ ] **把 metadata.yaml 里的 repo 改成你自己的仓库地址**
- [ ] **`git push` 之后再提交**

---

## 版本号规则

改了功能就升 `version`（`metadata.yaml` 里）。市场按这个判断有没有更新。

```
1.0.0  首版
1.0.1  修 bug
1.1.0  加功能
```

---

## 用户装完要做的三件事（写进 README 也写了）

1. 确认 AstrBot 里至少有一个人格
2. 想让她主动说话 → 打开 `proactive_enabled`
3. 想让说话风格更贴自己 → 填 `tone_notes`

`proactive_enabled` 默认是 **false**，这是故意的：先让人看到 `/冒一个` 的产出质量，
确认没问题再开，不然新用户第一天就被主动消息吓到。
