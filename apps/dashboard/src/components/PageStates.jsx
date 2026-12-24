import { Component, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  FieldGate,
  FieldFrame,
  LeafMark,
  Scarecrow,
  StormCloud,
  WormBurrowScene,
} from './Farm.jsx'

/* ===========================================================================
   Whole-page states.

   A page that cannot load, cannot be found, or crashed outright still belongs
   to the same farm as the rest of the studio: sky over a worked field, with the
   worm still turning soil along the bottom. Only the motif and the words change.
   =========================================================================== */

/** The crest that sits above every full-page message. */
function Brandmark() {
  return (
    <div className="mb-6 flex items-center justify-center gap-2.5">
      <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-foundry-400 to-foundry-700 text-white shadow-glow">
        <LeafMark className="h-5 w-5" />
      </span>
      <div className="text-left">
        <p className="text-[13px] font-bold leading-tight tracking-tight text-neutral-900">
          GrowGuide
        </p>
        <p className="text-[10.5px] font-medium leading-tight text-neutral-500">Foundry Studio</p>
      </div>
    </div>
  )
}

/**
 * The shared body of every full-page state: a motif, a code, a headline, a
 * sentence of plain explanation and whatever actions make sense.
 */
function FieldMessage({ motif, code, title, description, detail, actions, embedded = false }) {
  return (
    <FieldFrame embedded={embedded}>
      <Brandmark />

      <div className="mx-auto mb-5 flex justify-center">{motif}</div>

      {code ? (
        <p className="font-mono text-[42px] font-bold leading-none tracking-tight text-soil-700/80 sm:text-[56px]">
          {code}
        </p>
      ) : null}

      <h1 className="mt-3 text-[20px] font-bold tracking-tight text-neutral-900 sm:text-[24px]">
        {title}
      </h1>
      <p className="mx-auto mt-2 max-w-md text-[13.5px] leading-relaxed text-neutral-600">
        {description}
      </p>

      {detail ? (
        <pre className="mx-auto mt-4 max-w-md overflow-x-auto rounded-xl border border-soil-200/80 bg-soil-50/80 px-3 py-2 text-left font-mono text-[11px] leading-relaxed text-soil-800 shadow-furrow">
          {detail}
        </pre>
      ) : null}

      {actions ? (
        <div className="mt-6 flex flex-wrap items-center justify-center gap-2.5">{actions}</div>
      ) : null}
    </FieldFrame>
  )
}

/** 404 -- a path that is not on the map. */
export function NotFound({ embedded = false }) {
  return (
    <FieldMessage
      embedded={embedded}
      motif={<Scarecrow className="h-36 w-36 sm:h-44 sm:w-44" />}
      code="404"
      title="This path is not on the farm"
      description="The scarecrow has stood here a while and has not seen that page. It may have been
        harvested, renamed, or never planted at all."
      actions={
        <>
          <Link to="/" className="btn-primary">
            Back to the yard
          </Link>
          <button type="button" className="btn-soil" onClick={() => window.history.back()}>
            Retrace your steps
          </button>
        </>
      }
    />
  )
}

/** 403 -- the plot exists, the gate is shut. */
export function Forbidden({ embedded = false }) {
  return (
    <FieldMessage
      embedded={embedded}
      motif={<FieldGate className="h-36 w-36 sm:h-44 sm:w-44" />}
      code="403"
      title="This gate is padlocked"
      description="Your account does not hold the key to this part of the farm. An administrator can
        widen your role if you are meant to be in here."
      actions={
        <>
          <Link to="/" className="btn-primary">
            Back to the yard
          </Link>
          <Link to="/users" className="btn-soil">
            Who holds the keys
          </Link>
        </>
      }
    />
  )
}

/** 5xx and unhandled crashes -- weather, not navigation. */
export function FieldFailure({
  code = '500',
  title = 'A storm came through',
  description = 'Something upstream gave way while this page was being worked. Nothing you entered has been lost.',
  detail,
  onRetry,
  embedded = false,
}) {
  return (
    <FieldMessage
      embedded={embedded}
      motif={<StormCloud className="h-36 w-36 sm:h-44 sm:w-44" />}
      code={code}
      title={title}
      description={description}
      detail={detail}
      actions={
        <>
          <button
            type="button"
            className="btn-primary"
            onClick={onRetry || (() => window.location.reload())}
          >
            Clear the field and retry
          </button>
          <Link to="/" className="btn-soil">
            Back to the yard
          </Link>
        </>
      }
    />
  )
}

/**
 * The viewport-wide wait, used only by the auth gate.
 *
 * Deliberately quiet: no brandmark, no field, no hills. The gate re-checks the
 * session on every load, so anything louder flashes a whole branded screen at
 * someone who is already signed in. `delay` holds the render back so a fast
 * check shows nothing at all rather than a blink.
 */
export function FullPageLoader({ label = 'Turning the soil', delay = 350 }) {
  const [show, setShow] = useState(delay === 0)

  useEffect(() => {
    if (delay === 0) return undefined
    const timer = setTimeout(() => setShow(true), delay)
    return () => clearTimeout(timer)
  }, [delay])

  if (!show) return null

  return (
    <div className="flex min-h-screen flex-col items-center justify-center gap-3">
      <WormBurrowScene className="h-4 w-36 rounded-full" />
      <p className="text-[12.5px] text-soil-700">{label}…</p>
    </div>
  )
}

/**
 * Catches render-time crashes anywhere below it and shows the storm page rather
 * than a blank white screen.
 */
export class ErrorBoundary extends Component {
  constructor(props) {
    super(props)
    this.state = { error: null }
  }

  static getDerivedStateFromError(error) {
    return { error }
  }

  componentDidCatch(error, info) {
    // Left in place deliberately: without it a crash in production is invisible.
    console.error('[GrowGuide] uncaught render error', error, info)
  }

  render() {
    if (this.state.error) {
      return (
        <FieldFailure
          code="Crash"
          title="A furrow hit a rock"
          description="This screen stopped mid-row. Reloading usually clears it; if it keeps
            happening, the detail below is what to report."
          detail={this.state.error?.message || String(this.state.error)}
          onRetry={() => {
            this.setState({ error: null })
            window.location.reload()
          }}
        />
      )
    }
    return this.props.children
  }
}
