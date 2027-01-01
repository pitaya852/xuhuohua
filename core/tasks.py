import traceback
from datetime import datetime

from utils.logger import setup_logger
from utils.config import get_config, get_userData
from core.msg_builder import build_message
from core.browser import get_browser
from core.douyin_im import DouyinIM, STATUS_READY, JS_LOGIN_DOM, norm
from core.session_store import SessionStore, capture_state


config = get_config()
userData = get_userData()
logger = setup_logger(level=config.get("logLevel", "Info"))


def _normalize_targets(raw_targets, friend_entries=None):
    """把配置里的目标折成身份条目，匹配标准是 **uid**。

    界面保存的目标来自好友列表勾选（"好友名 (抖音号)" 形态），好友列表里
    同时记录了 uid / sec_uid（抖音内部 id，永久不变、永不重名）。这里按
    display/douyin_id 与好友条目做一次对照，把 uid / sec_uid 补到目标上 ——
    运行时就能按 uid 精确命中，显示名/抖音号只作兜底。

    friend_entries：profiles.json 里该账号的好友条目（display→uid/sec_uid 对照）。
    返回 [{display, douyin_id, uid, sec_uid, original}]。
    """
    # 对照表：display 与 douyin_id 两种键都能查到同一条好友身份
    by_display = {}
    by_douyin = {}
    for entry in friend_entries or []:
        if not isinstance(entry, dict):
            continue
        display = str(entry.get("display") or "").strip()
        douyin = str(entry.get("douyin_id") or "").strip()
        record = {
            "uid": str(entry.get("uid") or "").strip(),
            "sec_uid": str(entry.get("sec_uid") or "").strip(),
            "douyin_id": douyin,
        }
        if display and display.lower() not in by_display:
            by_display[display.lower()] = record
        if douyin and douyin.lower() not in by_douyin:
            by_douyin[douyin.lower()] = record

    out = []
    seen = set()
    for raw in raw_targets or []:
        text = str(raw or "").strip()
        if not text:
            continue
        display, douyin_id = text, ""
        if text.endswith(")") and " (" in text:
            name, _, tail = text.rpartition(" (")
            tail = tail[:-1].strip()
            if name.strip() and tail:
                display, douyin_id = name.strip(), tail
        # 对照好友条目补 uid / sec_uid（界面勾选产生的目标都能对照上）
        # 对照好友条目补 uid / sec_uid：
        #   - display 精确对照（勾选产生的「名字 (抖音号)」都能对上）
        #   - 手输纯抖音号时 display 就是抖音号，也要按 douyin_id 对照一次
        known = (
            by_display.get(display.lower())
            or by_douyin.get(douyin_id.lower())
            or by_douyin.get(display.lower())
            or {}
        )
        uid = str(known.get("uid") or "").strip()
        sec_uid = str(known.get("sec_uid") or "").strip()
        if not douyin_id:
            douyin_id = str(known.get("douyin_id") or "").strip()
        # 去重：同一目标两种写法都归到规范化后的键上
        key = norm(f"{display}{douyin_id}{uid}")
        if key in seen:
            continue
        seen.add(key)
        out.append({
            "display": display,
            "douyin_id": douyin_id,
            "uid": uid,
            "sec_uid": sec_uid,
            "original": text,
        })
    # 同一个好友既带了「名字 (抖音号)」又留了纯名字：两条都会命中同一个会话，
    # 会给同一个人发两条消息。带 uid / 抖音号的条目更精确，认它；纯名字条目丢弃。
    claimed = {
        norm(item["display"]) for item in out if item["uid"] or item["douyin_id"]
    }
    resolved = [
        item for item in out
        if item["uid"] or item["douyin_id"] or norm(item["display"]) not in claimed
    ]
    return resolved


def do_user_task(browser, username, cookies, targets, unique_id='', fingerprint=''):
    """一个账号的完整流程：门禁 → 滚动找人 → 发送 → 回执确认。

    实现委托给 `core.douyin_im.DouyinIM`：
      任务一（门禁）    DouyinIM 构造时自动完成，结论在 wait_ready() 里
      任务二（找人）    iter_find_and_select —— yield 时该会话已选中且 conv_id 已校验
      任务三（发送）    im.type_and_send —— 真实键盘事件 + HTTP/DOM 回执双确认
    拟人化节奏由 cloakbrowser 的 humanize 负责，这里不再叠加延迟。
    """
    sessions = SessionStore(unique_id, cookies, fingerprint)
    state = sessions.load()
    context = browser.new_context(**({'storage_state':state} if state else {}))
    context.set_default_navigation_timeout(
        config["browserActionTimeout"]
    )  # 导航超时（毫秒，config 已换算好）
    context.set_default_timeout(
        config["browserActionTimeout"]
    )  # 单次操作默认超时（毫秒）

    page = context.new_page()

    if state is None:
        context.add_cookies(cookies)

    im = None
    try:
        # 打开抖音网页聊天页面由库内部完成（先挂钩子再导航，顺序不可颠倒）
        # 扫描参数全部来自配置：总预算/门禁等待是秒，静默窗是毫秒（见 utils.config）
        im = DouyinIM(
            page,
            timeout=config["imScanTimeout"],
            ready_timeout=config["imReadyTimeout"],
            settle_ms=config["friendListSettleMs"],
            max_steps=config["imMaxSteps"],
        )

        res = im.wait_ready()
        if res.get("status") != STATUS_READY:
            # 终端态都要显式打印，方便从日志分辨是哪种失败
            reason = {
                "LOGGED_OUT": "未登录（没有 sessionid）",
                "EXPIRED": "登录已失效（有 sessionid 但服务端不认）",
                "LOGIN_LOST": "运行期掉登录",
                "TIMEOUT": "等待超时",
                "ERROR": "内部错误",
            }.get(res.get("status"), res.get("status"))
            logger.error(f"账号 {username} 操作前检查未通过：{reason}，跳过该账号")
            return {
                "ok": False,
                "reason": reason,
                "sent_ok": 0,
                "sent_fail": 0,
                "missing": [],
                "note": "",
            }

        logger.info(
            f"账号 {username} 门禁通过  user_id={res.get('user_id')} "
            f"nickname={res.get('nickname')} 会话列表就绪"
        )

        sent_ok = sent_fail = 0
        uncertain = []

        # 生成器：yield 出来的那一刻，对应好友的会话已经被选中。
        # 匹配标准是 uid（永久不变）。每个目标传一组键 (uid, sec_uid, 抖音号,
        # 显示名) —— 命中任一键即整组销账：既保证 uid 优先命中，又不会因为
        # 同一好友有多把键而给同一个人发两条消息（遗漏与重发一起防住）。
        search_keys = []
        for item in targets:
            keys = []
            if item.get("uid"):
                keys.append(item["uid"])
            if item.get("sec_uid"):
                keys.append(item["sec_uid"])
            if item.get("douyin_id"):
                keys.append(item["douyin_id"])
            fallback = norm(item["display"])
            if fallback:
                keys.append(fallback)
            search_keys.append(tuple(keys) if len(keys) > 1 else (keys[0] if keys else ()))
        for friend in im.iter_find_and_select(search_keys):
            logger.debug(f"账号 {username} 已选中好友 {friend['display']}，准备发送")
            message = build_message()
            r = im.type_and_send(friend, message)
            if not r["ok"] and r.get("safe_to_retry") is True:
                logger.warning(
                    f"账号 {username} → {friend['display']} 发送前失败，重试一次"
                )
                try:
                    if friend.get("reselect") and friend["reselect"]():
                        r = im.type_and_send(friend, message)
                except Exception:
                    logger.warning(traceback.format_exc())
            if r["ok"]:
                sent_ok += 1
                logger.info(
                    f"账号 {username} → {friend['display']} 发送成功"
                    f"（{r.get('via')} message_id={r.get('message_id') or '-'}）"
                )
            elif r.get("delivery_state") == "uncertain":
                uncertain.append(friend["display"])
                logger.warning(
                    f"账号 {username} → {friend['display']} 发送结果待确认，"
                    f"为避免重复未自动重试，请检查聊天记录：{r.get('reason') or ''}"
                )
            else:
                sent_fail += 1
                logger.warning(
                    f"账号 {username} → {friend['display']} 发送失败：{r.get('reason') or ''}"
                )
            # 发送完让列表状态落定，再继续滚动（发送会把该会话移到顶部）。
            # 400ms 实测足够：回执 HTTP 确认已经到了（发送成功才走到这），
            # 列表重排只是 DOM 动画；下一步是重新滚动定位，不依赖此刻的选中态。
            page.wait_for_timeout(400)

        scan = im.last_scan or {}
        logger.info(
            f"账号 {username} 扫描结束：停止原因={scan.get('stopped')} "
            f"步数={scan.get('steps')} 访问会话={scan.get('visited')} "
            f"发送成功={sent_ok} 发送失败={sent_fail} 待确认={len(uncertain)}"
        )
        if scan.get("missing"):
            # 这两句必须区分开：scanned_all=False 时"没找到"不代表"不存在"
            logger.warning(
                f"账号 {username} 未找到的目标：{scan['missing']}"
                f"（{scan.get('note')}）"
            )
        if scan.get("select_failed"):
            logger.warning(
                f"账号 {username} 找到但选中失败：{scan['select_failed']}"
            )

        folds = im.fold_groups()
        if any(v for v in folds.values() if v):
            logger.warning(
                f"账号 {username} 注意：折叠组/陌生人组里有内容 {folds}，"
                f"主列表扫不到，目标可能被折叠"
            )
        return {
            "ok": True,
            "reason": "",
            "sent_ok": sent_ok,
            "sent_fail": sent_fail,
            "sent_uncertain": len(uncertain),
            "uncertain": uncertain,
            "missing": list(scan.get("missing") or []),
            "note": scan.get("note") or "",
        }
    finally:
        if im is not None and im.ready:
            try:
                dom = page.evaluate(JS_LOGIN_DOM)
                if dom.get('hasChatRoot') and not dom.get('loginVisible'):
                    sessions.save(capture_state(context))
            except Exception:
                logger.warning('登录状态保存失败，请检查数据目录权限')
        if im is not None:
            try:
                im.detach()
            except Exception:
                pass
        context.close()


def runTasks():
    """跑一轮所有账号的任务。

    返回进程退出码：任一账号门禁失败或抛异常 → 1，否则 0。
    「部分好友没找到 / 发送失败」不计入整体失败（可能只是改名），只记日志。
    调度器靠这个退出码判断「今天是否算成功执行」。
    """
    logger.info("开始执行任务")
    logger.debug(f"当前配置如下：")
    logger.debug(f"消息模板: {config.get('messageTemplate', '未找到消息模板')}")
    logger.debug(f"一言类型: {config['hitokotoTypes']}")
    for user in userData:
        logger.debug(
            f"用户: {user.get('username', '未知用户')}, 目标好友: {user['targets']}"
        )

    failed = 0
    results: list = []
    # 多代理池按账号顺序分组：第 1-5 个账号走代理 1，第 6-10 个走代理 2……
    # （代理地址在 get_browser 里按 account_index 选，见 core/browser.py）
    total_accounts = len(userData)
    for account_index, user in enumerate(userData):
        cookies = user["cookies"]
        username = user.get("username", "未知用户")
        fingerprint = user.get("fingerprint", None)
        logger.info(f"开始处理账号 {username}（第 {account_index + 1}/{total_accounts} 个）")
        browser = None
        try:
            browser = get_browser(fingerprint, account_index=account_index, total=total_accounts)
            result = do_user_task(browser, username, cookies,
                                  _normalize_targets(user["targets"], user.get("friends")),
                                  user.get('unique_id', ''), fingerprint or '')
            results.append((username, result))
            if not result.get("ok"):
                failed += 1
                logger.error(f"账号 {username} 任务失败")
            else:
                logger.info(f"账号 {username} 任务完成")
        except Exception:
            failed += 1
            results.append(
                (
                    username,
                    {
                        "ok": False,
                        "reason": "任务异常",
                        "sent_ok": 0,
                        "sent_fail": 0,
                        "missing": [],
                        "note": "",
                    },
                )
            )
            logger.error(f"账号 {username} 任务异常：\n{traceback.format_exc()}")
        finally:
            if browser is not None:
                try:
                    browser.close()
                except Exception:
                    logger.warning(traceback.format_exc())

    _notify_summary(results, failed)

    if failed:
        logger.error(f"本轮共有 {failed} 个账号失败")
        return 1
    return 0


def _notify_summary(results: list, failed: int) -> None:
    """把本轮结果拼成文本，推送到用户配置的通知渠道。

    通知失败只记日志，绝不影响任务退出码 —— 调度器判断「今天是否成功」
    只看任务本身的结果。
    """
    notifications = config.get("notifications") or []
    if not notifications:
        return

    total_ok = sum(int(r.get("sent_ok") or 0) for _, r in results)
    total_fail = sum(int(r.get("sent_fail") or 0) for _, r in results)
    total_uncertain = sum(int(r.get("sent_uncertain") or 0) for _, r in results)

    lines = [f"抖音火花续期 · {datetime.now().strftime('%Y-%m-%d %H:%M')}"]
    for username, r in results:
        if r.get("ok"):
            mark = "⚠️" if r.get("sent_uncertain") else "✅"
            line = f"{mark} {username}：发送成功 {int(r.get('sent_ok') or 0)}"
            if r.get("sent_fail"):
                line += f"，失败 {int(r['sent_fail'])}"
            if r.get("sent_uncertain"):
                line += f"，待确认 {int(r['sent_uncertain'])}"
        else:
            line = f"❌ {username}：{r.get('reason') or '任务失败'}"
        lines.append(line)
        if r.get("uncertain"):
            lines.append(f"　待确认：{'、'.join(str(x) for x in r['uncertain'])}；请检查聊天记录，未自动重发")
        if r.get("missing"):
            lines.append(f"　未找到：{'、'.join(str(x) for x in r['missing'])}")
    lines.append("————————————")
    lines.append(
        f"本轮：{len(results) - failed}/{len(results)} 个账号成功，"
        f"共确认发送 {total_ok} 条，失败 {total_fail} 条，待确认 {total_uncertain} 条"
    )

    try:
        from core import notify

        for label, ok, message in notify.send_all(notifications, "\n".join(lines)):
            if ok:
                logger.info(f"通知已发送：{label}")
            else:
                logger.warning(f"通知发送失败：{label} - {message}")
    except Exception:
        logger.warning(f"通知发送异常：\n{traceback.format_exc()}")
