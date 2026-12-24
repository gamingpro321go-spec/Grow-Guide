import { useEffect, useMemo, useRef, useState } from 'react'
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import { useAuth } from '../lib/auth.jsx'
import { humanise } from '../lib/useApi.js'

export const NAV_SECTIONS = [
  {
    heading: 'Collection',
    items: [
      { to: '/', label: 'Overview', end: true, key: 'overview', icon: 'grid' },
      { to: '/sources', label: 'Data Sources', key: 'data-sources', icon: 'database' },
      { to: '/collector', label: 'Website Collector', key: 'website-collector', icon: 'globe' },
      { to: '/jobs', label: 'Ingestion Jobs', key: 'ingestion-jobs', icon: 'layers' },
      { to: '/job-queue', label: 'Job Queue', key: 'job-queue', icon: 'clock' },
      { to: '/documents', label: 'Documents', key: 'documents', icon: 'doc' },
    ],
  },
  {
    heading: 'Knowledge',
    items: [
      { to: '/knowledge', label: 'Extracted Knowledge', key: 'extracted-knowledge', icon: 'sparkles' },
      { to: '/knowledge-graph', label: 'Knowledge Graph', key: 'knowledge-graph', icon: 'nodes' },
      { to: '/species', label: 'Species Catalogue', key: 'species', icon: 'leaf' },
      { to: '/crops', label: 'Crop Database', key: 'crops', icon: 'sprout' },
      { to: '/soil-nutrients', label: 'Soil and Nutrients', key: 'soil-nutrients', icon: 'drop' },
      { to: '/diseases-pests', label: 'Diseases and Pests', key: 'diseases-pests', icon: 'shield' },
      { to: '/livestock', label: 'Livestock', key: 'livestock', icon: 'tag' },
      { to: '/fisheries', label: 'Fisheries', key: 'fisheries', icon: 'wave' },
      { to: '/forestry', label: 'Forestry', key: 'forestry', icon: 'tree' },
      { to: '/medicinal-plants', label: 'Medicinal Plants', key: 'medicinal-plants', icon: 'plus' },
      { to: '/research', label: 'Research', key: 'research', icon: 'book' },
      { to: '/ai', label: 'AI Intelligence', key: 'ai-intelligence', icon: 'bolt' },
      { to: '/images', label: 'Image Library', key: 'image-library', icon: 'image' },
    ],
  },
  {
    heading: 'Verification',
    items: [
      { to: '/duplicates', label: 'Duplicate Detection', key: 'duplicates', icon: 'copy' },
      { to: '/conflicts', label: 'Conflicts', key: 'conflicts', icon: 'alert' },
      { to: '/review-queue', label: 'Review Queue', key: 'review-queue', icon: 'check' },
      { to: '/submissions', label: 'Field Submissions', key: 'submissions', icon: 'inbox' },
      { to: '/languages', label: 'Language Management', key: 'languages', icon: 'translate' },
    ],
  },
  {
    heading: 'Distribution',
    items: [
      { to: '/packages', label: 'Knowledge Packages', key: 'packages', icon: 'box' },
      { to: '/publishing', label: 'Publishing', key: 'publishing', icon: 'send' },
    ],
  },
  {
    heading: 'System',
    items: [
      { to: '/ai-configuration', label: 'AI Configuration', key: 'ai-configuration', icon: 'key' },
      { to: '/users', label: 'Users and Roles', key: 'users-roles', icon: 'users' },
      { to: '/settings', label: 'System Settings', key: 'settings', icon: 'sliders' },
      { to: '/audit-logs', label: 'Audit Logs', key: 'audit-logs', icon: 'list' },
    ],
  },
]

const ICON_PATHS = {
  grid: 'M4 4h6v6H4V4zm10 0h6v6h-6V4zM4 14h6v6H4v-6zm10 0h6v6h-6v-6z',
  database: 'M4 7c0 1.7 3.6 3 8 3s8-1.3 8-3-3.6-3-8-3-8 1.3-8 3zm0 5c0 1.7 3.6 3 8 3s8-1.3 8-3M4 7v10c0 1.7 3.6 3 8 3s8-1.3 8-3V7',
  globe: 'M12 21a9 9 0 100-18 9 9 0 000 18zM3.6 9h16.8M3.6 15h16.8M12 3a14 14 0 010 18M12 3a14 14 0 000 18',
  layers: 'M12 3l9 5-9 5-9-5 9-5zm-9 9l9 5 9-5m-9 9l9-5M3 16l9 5',
  clock: 'M12 21a9 9 0 100-18 9 9 0 000 18zm0-13v4l3 2',
  doc: 'M7 3h7l5 5v13a1 1 0 01-1 1H7a1 1 0 01-1-1V4a1 1 0 011-1zm7 0v5h5',
  sparkles: 'M12 3l1.5 4.5L18 9l-4.5 1.5L12 15l-1.5-4.5L6 9l4.5-1.5L12 3zM5 17l.7 2.3L8 20l-2.3.7L5 23l-.7-2.3L2 20l2.3-.7L5 17z',
  nodes: 'M6 6h4v4H6V6zm8 8h4v4h-4v-4zm0-8h4v4h-4V6zM10 8h4m-6 2v4l6 2',
  leaf: 'M5 19c0-7 5-13 14-14 0 9-6 14-14 14zm3 0c2-4 4-6 7-8',
  sprout: 'M12 20V10m0 0c0-3 2.5-5 6-5 0 3.5-2 5-6 5zm0 2c0-2.5-2-4-5-4 0 3 2 4 5 4z',
  drop: 'M12 3s6 6.5 6 11a6 6 0 11-12 0c0-4.5 6-11 6-11z',
  shield: 'M12 3l7 3v5c0 4.5-3 8.2-7 10-4-1.8-7-5.5-7-10V6l7-3z',
  tag: 'M4 12l8-8h7v7l-8 8-7-7zm11-4h.01',
  wave: 'M3 12c2-3 4-3 6 0s4 3 6 0 4-3 6 0M3 17c2-3 4-3 6 0s4 3 6 0 4-3 6 0',
  tree: 'M12 3l5 6h-3l4 6H6l4-6H7l5-6zm0 12v6',
  plus: 'M12 5v14M5 12h14',
  book: 'M5 4h11a3 3 0 013 3v13H8a3 3 0 00-3 3V4zm0 14a3 3 0 013-3h11',
  bolt: 'M13 2L4 14h7l-1 8 10-12h-7l0-8z',
  image: 'M4 5h16a1 1 0 011 1v12a1 1 0 01-1 1H4a1 1 0 01-1-1V6a1 1 0 011-1zm3 10l4-4 3 3 3-3 3 4',
  copy: 'M8 8h10v12H8V8zm-4 8V4h10',
  alert: 'M12 9v4m0 4h.01M10.3 3.9L2.5 18a2 2 0 001.7 3h15.6a2 2 0 001.7-3L13.7 3.9a2 2 0 00-3.4 0z',
  check: 'M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z',
  inbox: 'M4 4h16l2 10v6H2v-6L4 4zm-2 10h6l1.5 2h5L16 14h6',
  translate: 'M4 6h10M9 4v2m-3 0c1 4 4 7 8 9m-2-9c-1 4-4 7-8 9m10 3l2.5-6L20 18m-4.5-2h3.5',
  box: 'M12 3l8 4.5v9L12 21l-8-4.5v-9L12 3zm0 9l8-4.5M12 12v9M12 12L4 7.5',
  send: 'M22 2L11 13M22 2l-7 20-4-9-9-4 20-7z',
  key: 'M15 7a4 4 0 10-3.8 5.2L5 18v3h3v-2h2v-2h2l1.2-1.2A4 4 0 0015 7z',
  users: 'M16 11a3 3 0 100-6 3 3 0 000 6zM8 11a3 3 0 100-6 3 3 0 000 6zm-4 9a4 4 0 014-4h2m4 4a4 4 0 014-4h0a4 4 0 014 4',
  sliders: 'M4 6h10m4 0h2M14 4v4M4 12h4m4 0h8M8 10v4M4 18h12m4 0h0M16 16v4',
  list: 'M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01',
}

function Icon({ name, className = 'h-4 w-4' }) {
  return (
    <svg
      viewBox="0 0 24 24"
      className={className}
      fill="none"
      stroke="currentColor"
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d={ICON_PATHS[name] || ICON_PATHS.grid} />
    </svg>
  )
}

function LeafMark() {
  return (
    <svg viewBox="0 0 24 24" className="h-4.5 w-4.5" fill="none" stroke="currentColor" strokeWidth="1.9">
      <path d="M4 20c0-8 6-14 16-15 0 10-5 16-13 16H4z" strokeLinejoin="round" />
      <path d="M8 20c2-5 5-8 9-10" strokeLinecap="round" />
    </svg>
  )
}

function CommandPalette({ open, onClose, onNavigate }) {
  const [query, setQuery] = useState('')
  const inputRef = useRef(null)

  const allItems = useMemo(
    () =>
      NAV_SECTIONS.flatMap((section) =>
        section.items.map((item) => ({ ...item, section: section.heading })),
      ),
    [],
  )

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q) return allItems.slice(0, 10)
    return allItems.filter(
      (i) => i.label.toLowerCase().includes(q) || i.section.toLowerCase().includes(q),
    )
  }, [allItems, query])

  useEffect(() => {
    if (open) {
      setQuery('')
      setTimeout(() => inputRef.current?.focus(), 20)
    }
  }, [open])

  if (!open) return null

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-black/25 px-4 pt-[12vh] backdrop-blur-sm"
      onClick={onClose}
    >
      <div
        className="animate-scale-in w-full max-w-lg overflow-hidden rounded-2xl border border-white/70 bg-white/90 shadow-apple-lg backdrop-blur-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center gap-3 border-b border-black/[0.06] px-4 py-3">
          <svg viewBox="0 0 24 24" className="h-4 w-4 text-neutral-400" fill="none" stroke="currentColor" strokeWidth="2">
            <circle cx="11" cy="11" r="7" />
            <path strokeLinecap="round" d="M20 20l-3.5-3.5" />
          </svg>
          <input
            ref={inputRef}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Jump to any page, tool, or setting…"
            className="w-full bg-transparent text-[14px] text-neutral-900 placeholder-neutral-400 focus:outline-none"
          />
          <kbd className="rounded-md border border-black/[0.08] bg-neutral-100 px-1.5 py-0.5 font-mono text-[10px] text-neutral-500">
            ESC
          </kbd>
        </div>

        <div className="max-h-80 overflow-y-auto p-2">
          {filtered.length === 0 ? (
            <p className="py-8 text-center text-[13px] text-neutral-500">
              No matching pages for “{query}”
            </p>
          ) : (
            filtered.map((item) => (
              <button
                key={item.to}
                type="button"
                onClick={() => {
                  onNavigate(item.to)
                  onClose()
                }}
                className="flex w-full items-center justify-between rounded-xl px-3 py-2 text-left text-[13px] text-neutral-800 transition hover:bg-foundry-50 hover:text-foundry-800"
              >
                <span className="flex items-center gap-2.5">
                  <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-black/[0.04] text-neutral-600">
                    <Icon name={item.icon} className="h-3.5 w-3.5" />
                  </span>
                  <span className="font-medium">{item.label}</span>
                </span>
                <span className="text-[11px] text-neutral-400">{item.section}</span>
              </button>
            ))
          )}
        </div>
      </div>
    </div>
  )
}

export default function AppLayout() {
  const { user, logout } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [open, setOpen] = useState(false)
  const [compact, setCompact] = useState(false)
  const [paletteOpen, setPaletteOpen] = useState(false)

  useEffect(() => {
    function onKey(e) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        setPaletteOpen((v) => !v)
      } else if (e.key === 'Escape') {
        setPaletteOpen(false)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  function handleLogout() {
    logout()
    navigate('/login', { replace: true })
  }

  const initials = (user?.email || 'G')
    .split('@')[0]
    .slice(0, 2)
    .toUpperCase()

  const linkClass = ({ isActive }) =>
    `group flex items-center gap-2.5 rounded-xl px-2.5 py-1.5 text-[12.5px] font-medium transition-all duration-150 ease-spring ${
      isActive
        ? 'bg-gradient-to-b from-foundry-500 to-foundry-700 text-white shadow-glow'
        : 'text-neutral-600 hover:bg-black/[0.045] hover:text-neutral-900'
    } ${compact ? 'justify-center px-2' : ''}`

  return (
    <div className="min-h-screen lg:flex">
      {/* Sidebar */}
      <aside
        className={`fixed inset-y-0 left-0 z-40 flex flex-col border-r border-black/[0.06] bg-white/75 backdrop-blur-2xl transition-all duration-300 ease-spring lg:sticky lg:top-0 lg:h-screen lg:translate-x-0 ${
          compact ? 'lg:w-[70px]' : 'lg:w-[244px]'
        } w-[256px] ${open ? 'translate-x-0 shadow-apple-lg' : '-translate-x-full'}`}
      >
        {/* Brand */}
        <div
          className={`flex h-14 items-center border-b border-black/[0.05] px-3.5 ${
            compact ? 'justify-center' : 'justify-between'
          }`}
        >
          <div className="flex items-center gap-2.5 overflow-hidden">
            <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-foundry-400 to-foundry-700 text-white shadow-glow">
              <LeafMark />
            </span>
            {!compact ? (
              <div className="truncate">
                <p className="text-[12.5px] font-bold tracking-tight text-neutral-900">
                  GrowGuide
                </p>
                <p className="text-[10px] font-medium text-neutral-400">Foundry Studio</p>
              </div>
            ) : null}
          </div>
          {!compact ? (
            <button
              type="button"
              onClick={() => setCompact(true)}
              className="hidden h-7 w-7 items-center justify-center rounded-lg text-neutral-400 transition hover:bg-black/[0.05] hover:text-neutral-700 lg:flex"
              title="Compact sidebar"
            >
              <svg viewBox="0 0 20 20" className="h-3.5 w-3.5" fill="none" stroke="currentColor" strokeWidth="1.8">
                <path strokeLinecap="round" strokeLinejoin="round" d="M12.5 5l-5 5 5 5" />
              </svg>
            </button>
          ) : null}
        </div>

        {compact ? (
          <button
            type="button"
            onClick={() => setCompact(false)}
            className="mx-auto mt-2 hidden h-7 w-7 items-center justify-center rounded-lg text-neutral-400 transition hover:bg-black/[0.05] hover:text-neutral-700 lg:flex"
            title="Expand sidebar"
          >
            <svg viewBox="0 0 20 20" className="h-3.5 w-3.5" fill="none" stroke="currentColor" strokeWidth="1.8">
              <path strokeLinecap="round" strokeLinejoin="round" d="M7.5 5l5 5-5 5" />
            </svg>
          </button>
        ) : null}

        <nav className="flex-1 overflow-y-auto px-2.5 py-3">
          {NAV_SECTIONS.map((section) => (
            <div key={section.heading} className="mb-4">
              {!compact ? (
                <p className="px-2.5 pb-1 text-[10px] font-semibold uppercase tracking-[0.08em] text-neutral-400">
                  {section.heading}
                </p>
              ) : (
                <div className="mx-3 mb-1.5 border-t border-black/[0.06]" />
              )}
              <div className="space-y-0.5">
                {section.items.map((item) => (
                  <NavLink
                    key={item.to}
                    to={item.to}
                    end={item.end}
                    className={linkClass}
                    title={compact ? item.label : undefined}
                    onClick={() => setOpen(false)}
                  >
                    <Icon name={item.icon} className="h-[15px] w-[15px] shrink-0 opacity-90" />
                    {!compact ? <span className="truncate">{item.label}</span> : null}
                  </NavLink>
                ))}
              </div>
            </div>
          ))}
        </nav>

        {/* Mini Footer Status */}
        {!compact ? (
          <div className="border-t border-black/[0.05] p-3">
            <div className="rounded-xl border border-foundry-200/70 bg-foundry-50/75 px-3 py-2">
              <div className="flex items-center gap-1.5 text-[11px] font-semibold text-foundry-800">
                <span className="h-1.5 w-1.5 animate-pulse-soft rounded-full bg-foundry-500" />
                Open Knowledge Mode
              </div>
              <p className="mt-0.5 text-[10.5px] text-foundry-700/80">
                Extract · AI · Publish live
              </p>
            </div>
          </div>
        ) : null}
      </aside>

      {open ? (
        <button
          type="button"
          aria-label="Close navigation"
          className="fixed inset-0 z-30 bg-black/25 backdrop-blur-xs lg:hidden"
          onClick={() => setOpen(false)}
        />
      ) : null}

      {/* Main Content */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex h-14 items-center justify-between gap-3 border-b border-black/[0.06] bg-white/70 px-4 backdrop-blur-2xl sm:px-6">
          <div className="flex items-center gap-2.5">
            <button
              type="button"
              className="btn-secondary !px-2.5 !py-1.5 lg:hidden"
              onClick={() => setOpen((v) => !v)}
            >
              <Icon name="list" className="h-4 w-4" />
            </button>

            <button
              type="button"
              onClick={() => setPaletteOpen(true)}
              className="flex items-center gap-2.5 rounded-xl border border-black/[0.07] bg-white/80 px-3 py-1.5 text-[12.5px] text-neutral-500 shadow-apple-pill transition hover:border-black/[0.14] hover:bg-white sm:w-64"
            >
              <svg viewBox="0 0 24 24" className="h-3.5 w-3.5 shrink-0 text-neutral-400" fill="none" stroke="currentColor" strokeWidth="2">
                <circle cx="11" cy="11" r="7" />
                <path strokeLinecap="round" d="M20 20l-3.5-3.5" />
              </svg>
              <span className="hidden flex-1 text-left sm:inline">Quick jump…</span>
              <kbd className="hidden rounded border border-black/[0.08] bg-neutral-100 px-1.5 py-0.5 font-mono text-[10px] text-neutral-500 sm:inline">
                ⌘K
              </kbd>
            </button>
          </div>

          <div className="flex items-center gap-2.5">
            <NavLink
              to="/ai-configuration"
              className="inline-flex items-center gap-1.5 rounded-full border border-foundry-200/80 bg-foundry-50/90 px-3 py-1.5 text-[12px] font-semibold text-foundry-800 shadow-apple-pill transition hover:-translate-y-[1px] hover:bg-foundry-100"
              title="Configure Gemini 3.5, OpenAI, or Claude API key"
            >
              <span className="h-2 w-2 animate-pulse-soft rounded-full bg-foundry-500" />
              <span className="hidden sm:inline">AI API Key</span>
              <span className="sm:hidden">AI</span>
            </NavLink>

            <div className="flex items-center gap-2 rounded-full border border-black/[0.06] bg-white/85 py-1 pl-1 pr-3 shadow-apple-pill">
              <span className="flex h-6 w-6 items-center justify-center rounded-full bg-gradient-to-br from-neutral-700 to-neutral-900 text-[10px] font-bold text-white">
                {initials}
              </span>
              <div className="hidden text-left sm:block">
                <p className="max-w-[130px] truncate text-[11.5px] font-semibold leading-tight text-neutral-800">
                  {user?.email}
                </p>
                <p className="text-[10px] leading-tight text-neutral-500">{humanise(user?.role)}</p>
              </div>
            </div>

            <button
              type="button"
              onClick={handleLogout}
              className="btn-ghost !px-2.5 !py-1.5 text-[12px]"
              title="Sign out"
            >
              Sign out
            </button>
          </div>
        </header>

        <main key={location.pathname} className="page-enter min-w-0 flex-1 px-4 py-5 sm:px-6 sm:py-6">
          <div className="mx-auto max-w-[1380px]">
            <Outlet />
          </div>
        </main>

        <footer className="border-t border-black/[0.05] px-6 py-3 text-[11px] text-neutral-400">
          GrowGuide Foundry Studio · Press <kbd className="rounded border border-black/[0.08] bg-white/70 px-1 py-0.5 font-mono text-[10px]">⌘K</kbd> to jump anywhere
        </footer>
      </div>

      <CommandPalette
        open={paletteOpen}
        onClose={() => setPaletteOpen(false)}
        onNavigate={(to) => navigate(to)}
      />
    </div>
  )
}
