# 条件（Conditions）速查

> 条件对象的完整清单、构造签名与求值语义（Watcher 的判定语言）。
> 适用版本：api_version 0.47.0 · 自 0.27 起

## 1. 本页覆盖

| 类别 | 内容 |
|---|---|
| 条件族 | 变化型 / 状态型 / 历史型 / 组合型 / 自定义 |
| 构造签名 | 每种条件的参数、默认值与一句话语义 |
| 求值 | `EvalContext` 与 `Condition.evaluate` 约定 |
| 触发策略 | `TriggerPolicy` 与默认选择规则 |
| 历史 | 历史样本如何保留、`VarSample` 字段 |

## 2. 导入位置

除 `EvalContext` 外，所有条件类与 `TriggerPolicy` 均可从 `pymud` 顶层导入：

```python
from pymud import Below, AllOf, TriggerPolicy, Watcher
from pymud.extras.conditions import EvalContext   # 仅扩展条件时用
from pymud.extras.history import VarSample        # 读历史样本时用
```

| 名字 | 顶层 `pymud` | `pymud.extras.conditions` |
|---|---|---|
| 全部条件类（`Changed` … `Not`） | ✅ 可导入 | ✅ |
| `TriggerPolicy` | ✅ 可导入 | ✅ |
| `EvalContext` | ❌ 未导出 | ✅ 可导入 |
| `VarSample` | ❌ 未导出 | 在 `pymud.extras.history` |

## 3. 变化型（边沿触发，组合受限）

只看**这一次变化的事实**（`is_edge = True`）。组合规则：`AnyOf` 允许任意多个变化型；`AllOf` 直接子条件中最多一个含变化型（其余须为状态型/历史型）；`Not` 不接受含变化型子条件（违反时构造抛 `TypeError`）。含变化型的组合 `is_edge=True`、默认策略 `EDGE`。

| 条件 | 构造签名 | 成立条件 |
|---|---|---|
| `Changed` | `Changed(key)` | 该变量发生了写入（`change == "set"`） |
| `Increased` | `Increased(key, *, min_delta=0)` | 该变量写入且为数值变大，增量 `>= min_delta` |
| `Decreased` | `Decreased(key, *, min_delta=0)` | 该变量写入且为数值变小，减量 `>= min_delta` |
| `Deleted` | `Deleted(key)` | 该变量被删除（`change == "delete"`） |
| `Created` | `Created(key)` | 该变量写入且旧值不存在（首次出现 / `setdefault` / 删除后重建） |
| `SetTo` | `SetTo(key, value)` | 该变量写入且新值等于 `value` |

| 要点 | 说明 |
|---|---|
| 默认触发策略 | `TriggerPolicy.EDGE`（每次求值为真即触发） |
| `Increased` / `Decreased` 的数值判定 | 依赖事件里的 `direction`（`"up"` / `"down"`）与 `delta`；`bool` 不算数值 |
| `Created` 与 `Changed` 的区别 | 覆盖已有值算 `Changed`，只有「不存在 → 存在」算 `Created` |
| `SetTo` 的比较 | 用安全相等比较，异常按不相等 |

## 4. 状态型（电平触发，可组合）

看**当前值**；变量不存在时统一为 `False`。

| 条件 | 构造签名 | 成立条件 |
|---|---|---|
| `Equals` | `Equals(key, value)` | 当前值安全相等；变量不存在为 `False` |
| `Below` | `Below(key, threshold)` | 数值型且当前值 `< threshold`；非数值为 `False` |
| `Above` | `Above(key, threshold)` | 数值型且当前值 `> threshold`；非数值为 `False` |
| `Between` | `Between(key, low, high)` | 数值型且 `low <= 当前值 <= high`（闭区间） |
| `Truthy` | `Truthy(key)` | 当前值 `bool()` 为真；变量不存在或转换抛异常为 `False` |

| 要点 | 说明 |
|---|---|
| 数值型定义 | `int` / `float`，**`bool` 不算数值**（`True` / `False` 参与 `Below` 等恒为 `False`） |
| 默认触发策略 | `TriggerPolicy.RISING`（由假变真才触发） |

## 5. 历史型（电平触发，可组合）

依赖变量**历史样本**；没有历史样本时统一为 `False`（不会凭空成立）。

| 条件 | 构造签名 | 成立条件 |
|---|---|---|
| `ConsecutiveRise` | `ConsecutiveRise(key, *, times=2, min_delta=0)` | 最近 `times` 次变化连续变大，每次增量 `>= min_delta` |
| `ConsecutiveFall` | `ConsecutiveFall(key, *, times=2, min_delta=0)` | 最近 `times` 次变化连续变小，每次减量 `>= min_delta` |
| `StableFor` | `StableFor(key, *, seconds)` | 最后一次变化距今 `>= seconds` 秒（值已稳定） |
| `ChangedRecently` | `ChangedRecently(key, *, seconds)` | 最近一次变化距今 `<= seconds` 秒（刚变过） |

| 要点 | 说明 |
|---|---|
| 历史样本数要求 | `ConsecutiveRise` / `ConsecutiveFall` 需要至少 `times + 1` 个样本，否则为 `False` |
| 数值型要求 | 连续型条件要求相邻样本均为数值（`bool` 不算） |
| 时间来源 | 历史样本记**单调钟**（`time.monotonic()`），不受系统校时影响 |
| 默认触发策略 | `TriggerPolicy.RISING` |

## 6. 组合型

| 条件 | 构造签名 | 语义 |
|---|---|---|
| `AllOf` | `AllOf(*conditions)` | 全部子条件成立 |
| `AnyOf` | `AnyOf(*conditions)` | 任一子条件成立 |
| `Not` | `Not(condition)` | 子条件取反 |

- 组合规则：`AnyOf` 可含任意多个变化型；`AllOf` 直接子条件最多一个含变化型（嵌套 `AnyOf` 视为一个边沿谓词）；`Not` 不接受含变化型子条件；违规抛 `TypeError`。
- 含变化型的组合 `is_edge=True`，默认策略 `EDGE`；混合 `AnyOf(变化型, 状态型)` 在 `EDGE` 下状态分支每次求值为真都会触发。
- 组合条件的 `keys` 是所有子条件 `keys` 的并集。

## 7. 自定义条件

| 条件 | 构造签名 | 判定函数收到什么 | 默认是否可组合 |
|---|---|---|---|
| `Predicate` | `Predicate(keys, func, *, is_edge=False)` | 按 `keys` 顺序传入的**当前值** | 可组合 |
| `Custom` | `Custom(keys, func, *, is_edge=False)` | 一个 `EvalContext` | 可组合 |
| `StorePredicate` | `StorePredicate(func, *, keys=None)` | 整个**变量容器**（`session.vars`） | 可组合（非变化型） |

| 要点 | 说明 |
|---|---|
| `Predicate` 的缺失处理 | 任一依赖变量不存在 → `False`，**不调用函数**；返回值经 `bool()` 归一化 |
| `Predicate` / `Custom` 的 `keys` | 必填：单个字符串或字符串序列；函数内读未声明的变量**不会触发求值** |
| `Custom` 的用途 | 需要读历史序列、或区分「变量不存在」与「值为 `None`」时用 |
| `StorePredicate` 的 `keys` | 可省略；省略时为 **wildcard**：任意变量变化都求值，且**不保留任何历史** |
| 判定函数抛异常 | 异常向上传播，由注册表隔离（记日志、不更新 latch），不影响其它订阅 |
| `is_edge=True` | 将自定义条件声明为变化型（按 `AllOf` / `AnyOf` / `Not` 规则参与组合） |
| `StorePredicate` 默认策略 | `RISING`（与状态型一致） |

## 8. 求值上下文 `EvalContext`

自定义条件（`Custom`）收到的上下文对象：

| 成员 | 类型 | 说明 |
|---|---|---|
| `store` | 变量容器 | 求值所针对的 `ObservableDict` |
| `event` | `VarChangedEvent \| None` | 引发本次求值的变化事件；无事件时为 `None` |
| `changed_key` | `str \| None` | 本次变化的变量名 |
| `direction` | `str` | `"up"` / `"down"` / `"none"` |
| `delta` | `number \| None` | 本次变化量（非数值时 `None`） |
| `now` | `float` | 求值时刻（单调钟） |
| `get(key)` | 任意值 | 变量当前值；不存在返回 `MISSING` |
| `exists(key)` | `bool` | 变量是否存在 |
| `history(key)` | `tuple[VarSample, ...]` | 历史样本（旧 → 新） |
| `previous(key)` | 任意值 | 上一个值；没有历史时返回 `MISSING` |

- `MISSING` 是「不存在」哨兵，从 `pymud.extras.observable` 导入；`MISSING` 为假值，可与 `None` 区分。
- 条件求值是**纯函数**：给定上下文返回 `True` / `False`，不产生副作用。是否「触发」由 `TriggerPolicy` 决定，不写在条件里。

## 9. 触发策略 `TriggerPolicy`

| 成员 | 值 | 语义 |
|---|---|---|
| `EDGE` | `"edge"` | 每次求值为真就触发（**变化型**条件的默认） |
| `RISING` | `"rising"` | 由假变真才触发（**状态型 / 历史型 / 自定义**条件的默认，去抖） |
| `FALLING` | `"falling"` | 由真变假才触发 |
| `ANY` | `"any"` | 每次求值都触发（不管真假） |

| 要点 | 说明 |
|---|---|
| 策略缺省 | 注册时按条件族自动选择：`is_edge` → `EDGE`，否则 `RISING` |
| latch | `RISING` / `FALLING` 维护「上次求值结果」；注册时**静默求值一次**建立基线（不触发） |
| `enabled=False` | 停用的订阅不求值、也不更新 latch（重新启用不会漏掉一次真值变化） |
| 与变量事件的关系 | 条件求值发生在**变量写入同步瞬间**；命中后的回调经事件总线异步派发 |

订阅方式（`Watcher` / `SimpleWatcher` / `@watcher` / `session.watch`）与 `policy` 用法见 [条件订阅（Watcher）](../scripting/watcher.md)。

## 10. 历史样本与保留规则

| 项 | 说明 |
|---|---|
| 样本类型 | `VarSample(at, value)`（`pymud.extras.history`） |
| `at` | 单调时刻（秒，`time.monotonic()`） |
| 容量 | 每个变量最多保留 32 个样本（满则覆盖最旧） |
| 何时保留 | **按需保留**：只有被条件声明依赖的 key（含 `store.watch(key)`）才记历史 |
| 注册时不补基准样本 | 条件注册前已存在的值不会进入历史 |
| 只记真实变化 | 重复赋同值不产生样本 |
| 引用而非快照 | `history(key)` 返回的是当前历史的引用视图，不是冻结快照 |
| 清空 | `session.vars.reset_history()` 清空全部历史 |

## 11. 常见误用

| 写法 | 结果 / 正确做法 |
|---|---|
| `AllOf(Below("hp", 30), Changed("mp"))` | 构造抛 `TypeError`；变化型条件不能组合 |
| `Watcher(session, Below("hp", 30), policy=TriggerPolicy.EDGE)` | 可运行但每次求值为真都触发；状态型通常要 `RISING` |
| 条件里读未声明的变量 | 不会触发求值；把依赖变量写进 `keys` |
| 用 `StableFor` 但没有历史样本 | 恒为 `False`；需先 `session.vars.watch(key)` 或让其它条件声明该 key |

## 12. 待补充（需实测 / 核对）

- `ChangedRecently` 的「最近」判定在事件间隔等于 `seconds` 边界时的表现需实测（源码为 `<=`）。
- `StorePredicate` wildcard 在高频变量写入下的性能影响需实测并给出建议阈值。
- `EvalContext.previous()` 与 `history()` 在仅注册条件、未显式 `watch` 时是否会补齐依赖键，需实测确认。
