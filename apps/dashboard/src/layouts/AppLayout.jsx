import { useState } from 'react'
import { NavLink, Outlet, useNavigate } from 'react-router-dom'
import { useAuth } from '../lib/auth.jsx'
import { humanise } from '../lib/useApi.js'

// The navigation mirrors the platform specification exactly. Screens whose
// backend is not built yet route to an honest status page rather than a
// mock-up with invented figures.
export const NAV_SECTIONS = [
  {
    heading: 'Collection',
    items: [
      { to: '/', label: 'Overview', end: true, key: 'overview' },
      { to: '/sources', label: 'Data Sources', key: 'data-sources' },
      { to: '/collector', label: 'Website Collector', key: 'website-collector' },
      { to: '/jobs', label: 'Ingestion Jobs', key: 'ingestion-jobs' },
      { to: '/job-queue', label: 'Job Queue', key: 'job-queue' },
      { to: '/documents', label: 'Documents', key: 'documents' },
    ],
  },
  {
    heading: 'Knowledge',
    items: [
      { to: '/knowledge', label: 'Extracted Knowledge', key: 'extracted-knowledge' },
      { to: '/knowledge-graph', label: 'Knowledge Graph', key: 'knowledge-graph' },
      { to: '/species', label: 'Species Catalogue', key: 'species' },
      { to: '/crops', label: 'Crop Database', key: 'crops' },
      { to: '/soil-nutrients', label: 'Soil and Nutrients', key: 'soil-nutrients' },
      { to: '/diseases-pests', label: 'Diseases and Pests', key: 'diseases-pests' },
      { to: '/livestock', label: 'Livestock', key: 'livestock' },
      { to: '/fisheries', label: 'Fisheries', key: 'fisheries' },
      { to: '/forestry', label: 'Forestry', key: 'forestry' },
      { to: '/medicinal-plants', label: 'Medicinal Plants', key: 'medicinal-plants' },
      { to: '/research', label: 'Research', key: 'research' },
      { to: '/ai', label: 'AI Intelligence', key: 'ai-intelligence' },
      { to: '/images', label: 'Image Library', key: 'image-library' },
    ],
  },
  {
    heading: 'Verification',
    items: [
      { to: '/duplicates', label: 'Duplicate Detection', key: 'duplicates' },
      { to: '/conflicts', label: 'Conflicts', key: 'conflicts' },
      { to: '/review-queue', label: 'Review Queue', key: 'review-queue' },
      { to: '/submissions', label: 'Field Submissions', key: 'submissions' },
      { to: '/languages', label: 'Language Management', key: 'languages' },
    ],
  },
  {
    heading: 'Distribution',
    items: [
      { to: '/packages', label: 'Knowledge Packages', key: 'packages' },
      { to: '/publishing', label: 'Publishing', key: 'publishing' },
    ],
  },
  {
    heading: 'Administration',
    items: [
      { to: '/ai-configuration', label: 'AI Configuration', key: 'ai-configuration' },
      { to: '/users', label: 'Users and Roles', key: 'users-roles' },
      { to: '/settings', label: 'System Settings', key: 'settings' },
      { to: '/audit-logs', label: 'Audit Logs', key: 'audit-logs' },
    ],
  },
]

function Leaf() {
  return (
    <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="1.8">
      <path d="M4 20c0-8 6-14 16-15 0 10-5 16-13 16H4z" strokeLinejoin="round" />
      <path d="M8 20c2-5 5-8 9-10" strokeLinecap="round" />
    </svg>
  )
}

export default function AppLayout() {
  const { user, logout } = useAuth()
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)

  function handleLogout() {
    logout()
    navigate('/login', { replace: true })
  }

  const linkClass = ({ isActive }) =>
    `block rounded-lg px-3 py-2 text-sm transition ${
      isActive
        ? 'bg-foundry-50 font-semibold text-foundry-800'
        : 'text-neutral-600 hover:bg-neutral-100 hover:text-neutral-900'
    }`

  return (
    <div className="min-h-screen lg:flex">
      <aside
        className={`fixed inset-y-0 left-0 z-40 w-72 overflow-y-auto border-r border-neutral-200 bg-white transition-transform lg:static lg:translate-x-0 ${
          open ? 'translate-x-0' : '-translate-x-full'
        }`}
      >
        <div className="flex items-center gap-3 border-b border-neutral-200 px-5 py-4">
          <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-foundry-600 text-white">
            <Leaf />
          </span>
          <div>
            <p className="text-sm font-semibold tracking-tight text-neutral-900">
              GROWGUIDE FOUNDRY
            </p>
            <p className="text-xs text-neutral-500">Agricultural knowledge platform</p>
          </div>
        </div>

        <nav className="px-3 py-4">
          {NAV_SECTIONS.map((section) => (
            <div key={section.heading} className="mb-5">
              <p className="px-3 pb-1.5 text-[11px] font-semibold uppercase tracking-wider text-neutral-400">
                {section.heading}
              </p>
              {section.items.map((item) => (
                <NavLink
                  key={item.to}
                  to={item.to}
                  end={item.end}
                  className={linkClass}
                  onClick={() => setOpen(false)}
                >
                  {item.label}
                </NavLink>
              ))}
            </div>
          ))}
        </nav>
      </aside>

      {open ? (
        <button
          type="button"
          aria-label="Close navigation"
          className="fixed inset-0 z-30 bg-neutral-900/20 lg:hidden"
          onClick={() => setOpen(false)}
        />
      ) : null}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex items-center justify-between gap-4 border-b border-neutral-200 bg-white/90 px-5 py-3 backdrop-blur">
          <button
            type="button"
            className="btn-secondary lg:hidden"
            onClick={() => setOpen((v) => !v)}
          >
            Menu
          </button>
          <div className="ml-auto flex items-center gap-3">
            <NavLink
              to="/ai-configuration"
              className="inline-flex items-center gap-2 rounded-lg border border-foundry-200 bg-foundry-50 px-3 py-1.5 text-xs font-semibold text-foundry-800 hover:bg-foundry-100"
              title="Add or update your Gemini, OpenAI, or Claude API key for extraction and Q&A"
            >
              <span className="h-2 w-2 rounded-full bg-foundry-600" />
              AI API Key
            </NavLink>
            <div className="text-right">
              <p className="text-sm font-medium text-neutral-800">{user?.email}</p>
              <p className="text-xs text-neutral-500">{humanise(user?.role)}</p>
            </div>
            <button type="button" className="btn-secondary" onClick={handleLogout}>
              Sign out
            </button>
          </div>
        </header>

        <main className="min-w-0 flex-1 px-5 py-6">
          <Outlet />
        </main>

        <footer className="border-t border-neutral-200 px-5 py-3 text-xs text-neutral-500">
          Open Knowledge Mode active — extract from public sources, synthesize with AI, review,
          and publish directly to the live GrowGuide knowledge feed.
        </footer>
      </div>
    </div>
  )
}
