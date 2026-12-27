# 装饰器

> 用装饰器在 `IConfig` 中声明式创建对象：`@alias` / `@trigger` / `@timer` / `@gmcp` / `@watcher` / `@exception`。
> 适用版本：api_version 0.44.0 · 自 0.27 起

## 1. 本页覆盖
- 六个装饰器的参数与回调签名
- 叠加多个装饰器与一个函数多个 pattern
- 装饰器与对象构造的等价关系
- 异步回调自动建任务
- `@exception`（旧 `@async_exception` 已合并）

## 2. 导入与使用前提

- 全部从 `pymud` 顶层导入：`from pymud import IConfig, alias, trigger, timer, gmcp, watcher, exception`。
- 装饰器只能标记 **`IConfig`（或 `IConfigBase`）子类的方法**，并由配置实例化阶段物化为对象；普通函数或非配置类里的装饰器不会自动创建对象。
- 装饰器方法必须在 `IConfig` 构造里调用 `super().__init__(session, *args, **kwargs)`（详见 [模块与 IConfig](module-and-config.md)）。

## 3. 参数表与回调签名

| 装饰器 | 签名（常用参数） | 回调方法签名（self 之外） |
|---|---|---|
| `@alias` | `alias(patterns, id=None, group="", enabled=True, ignoreCase=False, isRegExp=True, keepEval=False, expandVar=True, priority=100, oneShot=False, *args, **kwargs)` | `(id, line, wildcards)` |
| `@trigger` | 同 `@alias`，另有 `raw=False` | `(id, line, wildcards)` |
| `@timer` | `timer(timeout, id=None, group="", enabled=True, *args, **kwargs)`；`kwargs` 可继续传 `oneShot=` 等 | `(id)` |
| `@gmcp` | `gmcp(name, group="", enabled=True, *args, **kwargs)`；`name` 即 GMCP 包名，也是对象 id | `(id, value, value_exp)` |
| `@watcher` | `watcher(condition, id=None, group="", enabled=True, policy=None, *args, **kwargs)` | `(id, event)` |
| `@exception` | `exception(func)`（无括号） | 原方法签名不变 |

参数说明：

- `patterns`：字符串表示单行匹配；列表/元组表示多行顺序匹配。
- `isRegExp=True` 使用 Python 正则（`re.match`）；`False` 时单行字符串按子串包含匹配。
- `priority` 越小越先匹配；`keepEval=True` 命中后继续匹配后续对象。
- `raw=True`（仅 `@trigger`）匹配带 ANSI 控制序列的原始文本。
- `@gmcp` 的 `value` 为原始文本，`value_exp` 为尝试 `json.loads` 后的结果（失败则为原文本）。
- `@watcher` 的 `policy` 缺省按条件族自动选（变化型 `EDGE`，其余 `RISING`）；详见 [watcher.md](watcher.md)。
- `@exception` 写 `@exception`，不加括号。

## 4. 叠加装饰器与多个 pattern

- 同一个方法可叠加多个装饰器；每个装饰器都会创建一个对应对象，回调都指向同一个方法。
- 装饰器按**自下而上**的顺序被应用（列表顺序与书写顺序相反），回调始终绑定到原始方法。
- 想用一个处理函数响应多个独立模式，有两种写法：
  1. 叠加多个 `@trigger` / `@alias`（各自可带不同参数与 `id`，建议给出不同 `id` 避免冲突）；
  2. 在单个正则里使用 `(模式A|模式B)` 分支。

```python
from pymud import Below, IConfig, trigger, watcher

class DemoConfig(IConfig):
    @trigger(r"^你到了(.+)$", id="tri_arrive", group="move")
    @trigger(r"^你进入了(.+)$", id="tri_enter", group="move")
    def on_enter(self, id, line, wildcards):
        self.session.setVariable("room", wildcards[0])

    @watcher(Below("hp", 30), id="wri_hp_low", group="alert")
    async def on_low_hp(self, id, event):
        await self.session.exec_async("use huaidan")
```

> 上例两个 `@trigger` 会生成两个对象；`@watcher` 的异步方法在条件命中时自动调度为任务。

## 5. 与对象构造的等价关系

装饰器只是把参数与方法记录成标记，实例化时创建的对象与直接构造**完全等价**：

| 装饰器写法 | 等价的对象构造 |
|---|---|
| `@alias(patterns, **kw)` | `Alias(session, patterns, onSuccess=bound_method, **kw)` |
| `@trigger(patterns, **kw)` | `Trigger(session, patterns, onSuccess=bound_method, **kw)` |
| `@timer(timeout, **kw)` | `Timer(session, timeout=timeout, onSuccess=bound_method, **kw)` |
| `@gmcp(name, **kw)` | `GMCPTrigger(session, name=name, onSuccess=bound_method, **kw)` |
| `@watcher(condition, **kw)` | `Watcher(session, condition, onSuccess=bound_method, **kw)` |

- 装饰器创建的对象登记在 `self.objs`（只读属性）中，可用 `self.objs.<id>` 或 `self.obj(id)` 获取。
- 需要完全控制对象参数或运行时动态创建时，直接用构造器；对象创建即注册到会话。
- `@gmcp` 没有单独 `id` 参数；对象 `id` 固定等于 `name`，重复包名会互相覆盖，需避免创建同名 `GMCPTrigger`。

## 6. 异步回调

- 回调函数可以写成 `async def`（包括装饰器方法）。
- 同步回调被直接调用；`async def` 回调会被自动包装为任务（`create_task`）交给所属对象/会话管理，不阻塞当前匹配流程。
- 自动建任务的回调异常会通过会话错误输出打印；不要假设异步回调会在下一行命令之前执行完。
- 需要等待异步结果时，请在回调外创建任务/等待对象，或在回调内显式 `await`；详见 [异步与任务](async-and-tasks.md)。

## 7. `@exception` 异常装饰器

- 用于包装同步方法或 `async def` 方法；捕获执行期异常（`Exception`，不含取消类 `BaseException`），打印函数位置与完整 traceback 到会话错误输出。
- 可解析 `self` 为会话的场景：`Session` 本身，或带 `session` 属性的对象（`Trigger` 等匹配对象、`IConfig`、模块信息对象）。其它对象上使用时若无法定位会话，会重新抛出原异常。
- 旧版 `@async_exception` 已合并进 `@exception`，不再单独提供；同步/异步方法统一写 `@exception`。

```python
from pymud import IConfig, exception, trigger

class SafeConfig(IConfig):
    @exception
    @trigger(r"^\[测试\]$")
    def on_test(self, id, line, wildcards):
        raise RuntimeError("示例错误：会被打印到会话错误输出")
```

## 8. 待补充（需实测 / 截图）
- 叠加多个同类装饰器时的对象枚举顺序与 `self.objs` 展示实拍。
- 异步回调与 `@exception` 组合时的错误输出样式。
