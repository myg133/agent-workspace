// aw-wake: unified OMP wake extension for workspace and single.
// Sources: MCP notifications/message from the aw server, plus .aw/wake/<agent>.json.
// One installed file; dedupe by message id; owner/session/role guards preserved.
//
// Only the MAIN session owns wake. omp re-binds extension factories to every
// subagent session in the same process, with the same inherited AW_AGENT_ID;
// an instance created for a subagent would take over the poller, mark message
// ids as seen in the shared .aw/omp-wake-seen file, and steer into the
// subagent's (transient, later dead) session — every real wake then ends as
// `agent.continue skipped … session-unavailable` and the main session never
// wakes. So the poller is installed from `session_start`, where ctx tells the
// agent kind; subagent loads leave the main instance alone.
import { appendFileSync, existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { homedir } from 'node:os'
import { dirname, join, resolve } from 'node:path'

const POLL_MS = 2000
const MAX_PARENT_LOOKUP = 8
const AGENT = String(process.env.AW_AGENT_ID || '').trim()
const SESSION = String(process.env.AW_SESSION_ID || process.env.PI_SESSION_ID || process.env.DSH_SESSION_ID || '').trim()
const ROLE = String(process.env.AW_ROLE || '').trim().toLowerCase()
const SUBAGENT = /^(1|true|yes|on)$/i.test(String(process.env.AW_SUBAGENT || process.env.AW_NO_MSG || ''))
const WAKE_DISABLE = ['1', 'true', 'yes'].includes(String(process.env.AW_WAKE_DISABLE || '').toLowerCase())
const LOG = process.env.AW_WAKE_LOG || process.env.AW_BUS_LOG || process.env.AW_OMP_WAKE_LOG || join(homedir(), '.omp', 'logs', 'aw-wake.log')

try { mkdirSync(dirname(LOG), { recursive: true }) } catch {}

function note(line: string) {
  try { appendFileSync(LOG, new Date().toISOString() + ' ' + line + '\n') } catch {}
}

function readJson(file: string): any {
  try { return JSON.parse(readFileSync(file, 'utf8')) } catch { return undefined }
}

function findRoot(start = process.cwd()): string {
  const explicit = String(process.env.AW_SINGLE_ROOT || process.env.AW_WORKSPACE_ROOT || '').trim()
  if (explicit) return resolve(explicit)
  let dir = resolve(start)
  for (let i = 0; i < MAX_PARENT_LOOKUP; i += 1) {
    if (existsSync(join(dir, '.aw'))) return dir
    const parent = dirname(dir)
    if (parent === dir) break
    dir = parent
  }
  return ''
}

function configOf(root: string): any {
  return root ? readJson(join(root, '.aw', 'config.json')) || {} : {}
}

function isSingle(root: string): boolean {
  const cfg = configOf(root)
  return String(cfg.profile || '').toLowerCase() === 'single' || (!!cfg.code_root && !!cfg.docs_root)
}

function pidAlive(pid: number): boolean {
  if (!pid || pid <= 0) return false
  try {
    process.kill(pid, 0)
    return true
  } catch (error: any) {
    return error?.code === 'EPERM'
  }
}

function sessionMismatch(root: string): boolean {
  if (!SESSION || !root) return false
  const map = readJson(join(root, '.aw', 'sessions', AGENT + '.map.json'))
  return !!(map && map.session_authoritative === true && map.session_id && String(map.session_id) !== SESSION)
}

function roleOf(root: string): string {
  const roster = readJson(join(root, 'BA', 'plan', 'agents.json'))
  const entries = Array.isArray(roster?.agents) ? roster.agents : []
  const entry = entries.find((item: any) => item && item.id === AGENT)
  const fromRoster = String(entry?.role || '').trim().toLowerCase()
  if (fromRoster) return fromRoster
  const session = readJson(join(root, '.aw', 'sessions', AGENT + '.json'))
  return String(session?.role || '').trim().toLowerCase() || ROLE
}

export default function (pi: any) {
  if (!AGENT || SUBAGENT || WAKE_DISABLE) {
    note('disabled agent=' + (AGENT || '-') + ' sub=' + SUBAGENT + ' wakeDisable=' + WAKE_DISABLE)
    return
  }
  const root = findRoot()
  const single = isSingle(root)
  const canReceive = !ROLE || ROLE === 'ba' || ROLE === 'planner' ||
    (ROLE === 'user-delegate' && !single)
  if (!canReceive) {
    note('disabled role=' + ROLE + ' agent=' + AGENT)
    return
  }
  const wakePath = root ? join(root, '.aw', 'wake', AGENT + '.json') : ''
  const seenPath = root ? join(root, '.aw', 'omp-wake-seen', AGENT + '.json') : ''
  const sessionPath = root ? join(root, '.aw', 'sessions', AGENT + '.json') : ''

  function ownsSingle(): boolean {
    if (!single || !sessionPath) return true
    const existing = readJson(sessionPath)
    return !(existing && Number(existing.pid) > 0 && Number(existing.pid) !== process.pid && pidAlive(Number(existing.pid)))
  }

  let local: { handleMcp: (event: any) => void; dispose: () => void } | undefined

  function createInstance(sessionId: string) {
    let disposed = false
    const seen = new Set<string>()
    const initial = readJson(seenPath)
    if (Array.isArray(initial?.ids)) {
      for (const id of initial.ids) seen.add(String(id))
    } else if (wakePath) {
      const current = readJson(wakePath)
      for (const m of current?.messages || []) if (m?.id) seen.add(String(m.id))
    }

    function saveSeen() {
      if (!seenPath) return
      try {
        mkdirSync(dirname(seenPath), { recursive: true })
        writeFileSync(seenPath, JSON.stringify({ ids: [...seen].slice(-2000) }, null, 2))
      } catch (error) {
        note('save-seen-error ' + String(error))
      }
    }
    saveSeen()

    function writeSession(pid: number) {
      if (!single || !sessionPath) return
      try {
        mkdirSync(dirname(sessionPath), { recursive: true })
        writeFileSync(sessionPath, JSON.stringify({
          agent_id: AGENT,
          role: String(process.env.AW_ROLE || '').trim(),
          session_id: sessionId || String(process.env.AW_SESSION_ID || '').trim() || ('proc-' + process.pid),
          pid: Number(pid || 0),
          pid_started_at: pid ? new Date(Date.now() - process.uptime() * 1000).toISOString() : '',
          host: String(process.env.COMPUTERNAME || process.env.HOSTNAME || ''),
          last_seen: new Date().toISOString(),
        }, null, 2))
      } catch (error) {
        note('session-error ' + String(error))
      }
    }

    let sessionTimer: any = null
    if (single) {
      writeSession(process.pid)
      sessionTimer = setInterval(() => writeSession(process.pid), 30000)
      process.on?.('exit', () => writeSession(0))
    }

    function deliver(raw: any, effectiveRoot: string, source: 'mcp' | 'wake') {
      if (disposed) return
      const id = String(raw?.id || '')
      if (!id || !effectiveRoot) return
      if (sessionMismatch(effectiveRoot)) {
        note('skip session-mismatch source=' + source + ' agent=' + AGENT)
        return
      }
      if (seen.has(id)) return
      seen.add(id)
      saveSeen()
      note('recv source=' + source + ' id=' + id + ' root=' + effectiveRoot + ' session=' + (sessionId || '-'))
      const label = source === 'mcp' ? 'bus' : 'local'
      const subject = raw?.subject ? ' ' + raw.subject : ''
      const role = roleOf(effectiveRoot)
      const hint = role === 'planner'
        ? '\n\n你是 Planner：先 `msg inbox`/`msg pending` 看索引，别在主会话展开消息正文、代码或 CI 日志。'
          + '需调查时先把待查消息落盘（`aw.py msg inbox --json --no-advance > .aw/tmp/triage/inbox.json`），'
          + '再用 `task` 工具（`tasks:[{agent:"scout",...}]`，任务卡给文件路径/消息 ID）拿 ≤30 行结论；'
          + '主会话只留结论、派发和拍板。'
        : (role === 'ba' || !role
          ? '\n\n请用 msg inbox 取正文；纯 fyi 可忽略。'
            + '\n需要读多文件/调用链/CI 日志或消息正文等较重调查时，直接用 `task` 工具派子 Agent'
            + '（只读 `agent:"scout"`；按角色契约实现/验证用 `agent:"task"`），主会话只留结论、状态和对外沟通；'
            + '单文件小改或 1–2 条命令能结束的可自己做。'
          : '\n\n请用 msg inbox 取正文；纯 fyi 可忽略。')
      const text = '[' + label + '] 收到 1 条消息（' + AGENT + '）：\n- ' + id + ' ' +
        (raw?.from || '') + ' ' + (raw?.type || '') + (raw?.expect ? '/' + raw.expect : '') + subject +
        hint
      try {
        pi.sendUserMessage(text, { deliverAs: 'steer' })
        note('steer source=' + source + ' id=' + id)
      } catch (error) {
        seen.delete(id)
        saveSeen()
        note('steer-error source=' + source + ' id=' + id + ' ' + String(error))
      }
    }

    function handleMcp(event: any) {
      try {
        if (disposed) return
        if (!event || event.server !== 'aw' || event.method !== 'notifications/message') return
        const data = (event.params && event.params.data) || {}
        const recipient = String(data.agent || '').trim()
        if (recipient && recipient !== 'all' && recipient !== AGENT) return
        const eventRoot = data.repo ? resolve(String(data.repo)) : root
        deliver(data, eventRoot, 'mcp')
      } catch (error) {
        note('mcp-error ' + String(error))
      }
    }

    function tick() {
      if (disposed || !root) return
      const data = readJson(wakePath)
      const messages = Array.isArray(data?.messages) ? data.messages : []
      for (const m of messages) deliver(m, root, 'wake')
    }

    const timer = setInterval(tick, POLL_MS)
    tick()

    return {
      handleMcp,
      dispose: () => {
        disposed = true
        clearInterval(timer)
        clearInterval(sessionTimer)
      },
    }
  }

  function install(sessionId: string) {
    if (local) {
      local.dispose()
      local = undefined
    }
    const host = globalThis as any
    const registry: Map<string, any> = host.__awWakeRegistry ??= new Map()
    const previous = registry.get(AGENT)
    if (previous?.dispose) previous.dispose()
    const instance = createInstance(sessionId)
    local = instance
    registry.set(AGENT, instance)
    note('loaded agent=' + AGENT + ' root=' + (root || '-') + ' mode=' + (single ? 'single' : 'workspace') + ' session=' + (sessionId || '-'))
  }

  if (pi.on) {
    // Session action methods and ctx.agent are only live from session_start on;
    // this is also the only place that tells a main session from a subagent one.
    pi.on('session_start', (_event: any, ctx: any) => {
      const kind = String(ctx?.agent?.kind || 'main')
      if (kind !== 'main') {
        note('skip not-main agent=' + AGENT + ' kind=' + kind + ' name=' + String(ctx?.agent?.name || '-'))
        return
      }
      if (!ownsSingle()) {
        note('wake-disabled not-owner agent=' + AGENT + ' me=' + process.pid)
        return
      }
      let sessionId = ''
      try { sessionId = String(ctx?.sessionManager?.getSessionId?.() || '') } catch {}
      install(sessionId || SESSION)
    })
    pi.on('mcp_notification', (event: any) => {
      const current = local
      if (current?.handleMcp) current.handleMcp(event)
    })
  }
}
