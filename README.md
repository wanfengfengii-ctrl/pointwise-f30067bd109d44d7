# 社区摄影课匿名讲评工作台

社区中心的带课人在上课前把学员照片登记成组，用备课单录入比较卡。领到匿名纸页的学员按页号和照片位置讲评，带课人收课时按册号找回评语和被评原片。

## 运行

需要 Python 3.11。工作台和样例均离线运行。

```sh
python3 -B -m workbench.runtime serve --db workshop.sqlite3
python3 -B check_project.py
python3 -B -m workbench.runtime demo
```

浏览器打开 `http://127.0.0.1:8000/`。默认首次导入 `weekend` 场次，用 `serve --empty` 可从空库开场。首次初始化把表、所选数据和完成标记放在同一事务。重新启动使用原库，保留备课修改、签页和评语。选择空库也是一次完整初始化。演示使用独立临时目录。完整回归由项目运行环境提供的 `check_project.py` 启动，也可直接运行 `python3 -B -m unittest discover -s tests -t . -v`。

## 当天流程

1. 打开备课页或开立当天场次，查看随仓离线相册。图片为合成教学样片，PNG 文件存于 Base64 封装的 ZIP 包。
2. 登记照片组和按行排列的相册引用。以登记身份重排组内照片。同名组可分开登记和入卡。
3. 填写卡清单和牌序。每行比较卡填写两个同场组号，每行填写一枚代号。结构错误保留整版，合法但无解的编排可保存并继续编辑。
4. 勾选本次领号的组并打开校样。牌按文本精确比较，重复牌占有输入牌位，候选按其首现顺序排列。每张比较卡的两组必须异号，已签代号固定。孤立组也参与全场核定。
5. 选择一个完整组合签发。旧表单按提交时的实际编排核定。仍可兑现则照原选签出，否则保留原选并给出当前可签组合或无解。
6. 原页按号领取。匿名页只有代号、照片和全页格位。图片按页号和冻结格位交付。
7. 从备课页打开该纸页的讲评入口，按从 1 开始的全页位置登记评语。同一位置的多条评语按登记顺序保留。
8. 用备课页的收课动作冻结讲评册。空册合法，重复收课返回同一册号。册中保留原页链接和原片出处，随后录入的活动评语不回填原册。

样例的 A、B 通过 X 相连，两枚牌下 A、B 只能同号。签出 A=1、B=1 后 X 只余 2。增加 A–B 会使当前编排无解，旧纸页仍可领取。牌序缺少已绑代号时当前也无解。空场的空指派可行，空选签没有签发动作，有组无牌时无解。

## HTTP 接口

GET 请求使用查询参数，POST 表单使用 `application/x-www-form-urlencoded` 和 UTF‑8。重复字段按发送顺序解释。成功写入以 303 跳往可查看结果的页面。

| 请求 | 字段和结果 |
| --- | --- |
| GET `/` 或 `/prepare` | 首页列场次。`/prepare?session=weekend` 展示组、编排状态、相册和已有签页。 |
| POST `/session` | `session` 场号和 `title` 场名。重复场号保留已有场次。 |
| POST `/groups` | `session`、`title`、按行输入的 `references`。 |
| POST `/order` | `session`、`group`、用空白分隔的照片登记号 `order`，每项恰一次。 |
| POST `/layout` | `session`、按行排列的 `cards` 和 `labels`。空文本表示空清单。 |
| GET `/preview` | `session`、按所需顺序重复的 `group`。可选重复 `label` 与组逐项对应，用于回显当前可选组合。 |
| POST `/sign` | `session`、按序重复的 `group` 及等长的 `label`。可延伸时返回原页位置。冲突时以 409 返回保留原选的校样。 |
| GET `/sheet/{页号}` 和 `/sheet/{页号}/photo/{格位}` | 读取原匿名纸页和格位的 PNG。 |
| GET `/album` | 用 `ref` 查看已知相册图片。 |
| GET `/discussion/{页号}` | 按原纸页位置查看和录入讲评。 |
| POST `/note` | `sheet`、`position`、`body`。无效位置不记评语。 |
| POST `/closeout`、GET `/book/{册号}` | 以 `session` 收课，并按原册号读回。 |

未知场、组、页、册和照片资源返回 404。错误表单、无效比较卡、重排或评语位置返回 400。未知组的校样和当前无解的校样均无签发动作。页号和册号由服务分配。

## Python 接口

`workbench.runtime.connect_database` 配置连接。`initialize_database` 负责新库初始化。`lesson.session.open_session`、`lesson.groups.register_group`、`lesson.order.confirm_photo_order`、`layout.revisions.save_layout` 和 `critique.notes.record_note` 由调用者在事务中执行。`press.context.load_press_context`、`press.options.available_options` 和 `press.options.layout_is_possible` 在同一读取事务内用于校样。`press.issue.issue_selection` 和 `critique.close.close_session` 接收空闲连接并管理各自的写事务。`press.sheets.read_sheet`、`critique.notes.read_page_notes` 和 `critique.close.read_closeout` 读取持久结果。域错误由相应模块的异常报告。

完整回归覆盖组及卡序、无效替换、联合选签、相关和无关改卡后的原表单重投、全场无解、历史页与讲评册、错误格位以及初始化和签存的原子性。演示打印实际取得的代号、后续 X 校样、原片和收课册出处。

## 对照讲评（CONTRAST-REVIEWS.md）

启用了对照讲评的签页只接受跨两格的对照评语，原单格录评入口对该页返回 409；未启用的签页、普通讲评和旧册沿用原规则。教师台与甲（A）、乙（B）两张讲评桌各持独立数据库，仅通过下载、导入的拨件、评语件和结束归还件交接，报文可延迟、乱序、重复投递。

```sh
python3 -B -m workbench.runtime serve --db desk-a.sqlite3 --port 8001 --empty --desk A
python3 -B -m workbench.runtime serve --db desk-b.sqlite3 --port 8002 --empty --desk B
python3 -B pair_lab.py drill
```

- 教师台：`GET /contrast`、`POST /contrast/enable`、`POST /contrast/regrant`、`POST /contrast/import`，拨件与来件经 `/contrast/download` 领取。
- 讲评桌：`GET /desk`、`POST /desk/import`、`POST /desk/note`、`POST /desk/finish`，结果按 `GET /desk/note?request=…`、`GET /desk/finish?grant=…` 查回，原件经 `/desk/download` 下载。
- 两侧导入均为 `multipart/form-data`，文件字段名 `packet`，按下载所得完整字节提交。业务冲突（改参、余额不足、错桌错页）返回 409 并保留原账，桌端回显当前余量。
- `pair_lab.py drill` 演示先收甲归还、给乙再拨、补齐正文后领册的完整流程；`check_project.py` 在原完整回归之外执行该四格演练。
