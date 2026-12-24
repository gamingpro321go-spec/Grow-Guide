import { useId } from 'react'

/* ===========================================================================
   Farm motifs.

   One place for every piece of field furniture the studio draws: the worm that
   stands in for a spinner, the soil it burrows through, and the scarecrows and
   weather that carry the error pages. Pages import from here rather than
   hand-rolling SVG, so the whole site keeps one farm.
   =========================================================================== */

/**
 * A smooth wave for the worm to travel along.
 *
 * Starts with one quadratic half-period and then reflects it with `T`, which
 * keeps the joins smooth and alternates crest and trough automatically. The
 * control point sits at twice the amplitude because a quadratic only reaches
 * halfway to its control.
 */
export function burrowPath({ from = 0, to = 240, y = 60, amplitude = 12, period = 80 }) {
  const half = period / 2
  let d = `M ${from} ${y} Q ${from + half / 2} ${y - amplitude * 2} ${from + half} ${y}`
  for (let x = from + half * 2; x <= to; x += half) {
    d += ` T ${x} ${y}`
  }
  return d
}

/**
 * The worm itself: the same burrow path stroked five times over.
 *
 * Every layer shares a 300-unit `pathLength` and shifts its dash by the same
 * amount per second, so they stay locked together as one animal -- loosened
 * soil trailing behind, segmented body, pale saddle, blunt head in front.
 * `scale` sizes the strokes for the viewBox it is dropped into.
 */
export function Worm({ d, scale = 1, duration = '2.8s', delay = '0s', showTrail = true }) {
  const uid = useId().replace(/:/g, '')
  const bodyId = `worm-body-${uid}`
  const skinId = `worm-skin-${uid}`
  const style = { '--worm-duration': duration, '--worm-delay': delay }

  const common = {
    d,
    pathLength: 300,
    fill: 'none',
    strokeLinecap: 'round',
    style,
  }

  return (
    <g>
      <defs>
        <linearGradient id={skinId} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="#e09aa2" />
          <stop offset="55%" stopColor="#c87a86" />
          <stop offset="100%" stopColor="#a85765" />
        </linearGradient>
        {/* The body doubles as a mask, so the ring segments only ever show on
            the worm and never along the empty stretch of tunnel. */}
        <mask id={bodyId} maskUnits="userSpaceOnUse">
          <path
            {...common}
            className="worm-body"
            stroke="#fff"
            strokeWidth={9 * scale}
          />
        </mask>
      </defs>

      {showTrail ? (
        <path
          {...common}
          className="worm-trail"
          stroke="#2f1f17"
          strokeOpacity="0.32"
          strokeWidth={15 * scale}
        />
      ) : null}

      <path {...common} className="worm-body" stroke={`url(#${skinId})`} strokeWidth={9 * scale} />

      <g mask={`url(#${bodyId})`}>
        <path
          {...common}
          className="worm-segments"
          stroke="#8f4350"
          strokeOpacity="0.38"
          strokeWidth={9 * scale}
          strokeLinecap="butt"
        />
      </g>

      {/* Clitellum: the pale saddle about a third of the way down the body. */}
      <path
        {...common}
        className="worm-band"
        stroke="#f0c3bb"
        strokeOpacity="0.85"
        strokeWidth={9.4 * scale}
      />

      {/* A blunt head, slightly fatter than the body, leading the way. */}
      <path {...common} className="worm-head" stroke="#b4626f" strokeWidth={11 * scale} />
    </g>
  )
}

/**
 * Inline spinner: a worm circling its burrow.
 *
 * Keeps the old `Spinner` call signature and reads correctly at 14px, where a
 * full soil cross-section would be mud. Sized by `className`.
 */
export function WormSpinner({ className = 'h-4 w-4', duration = '2.4s' }) {
  const uid = useId().replace(/:/g, '')
  const bodyId = `ring-body-${uid}`
  const skinId = `ring-skin-${uid}`
  const style = { '--worm-duration': duration }
  const ring = {
    cx: 12,
    cy: 12,
    r: 8.4,
    pathLength: 300,
    fill: 'none',
    strokeLinecap: 'round',
    style,
  }

  return (
    <svg viewBox="0 0 24 24" className={className} role="presentation" aria-hidden="true">
      <defs>
        <linearGradient id={skinId} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="#e09aa2" />
          <stop offset="100%" stopColor="#a85765" />
        </linearGradient>
        <mask id={bodyId} maskUnits="userSpaceOnUse">
          <circle {...ring} className="worm-body" stroke="#fff" strokeWidth="3.6" />
        </mask>
      </defs>

      {/* The burrow it runs in. */}
      <circle cx="12" cy="12" r="8.4" fill="none" stroke="currentColor" strokeOpacity="0.16" strokeWidth="5.2" />
      <circle {...ring} className="worm-trail" stroke="#2f1f17" strokeOpacity="0.2" strokeWidth="5" />
      <circle {...ring} className="worm-body" stroke={`url(#${skinId})`} strokeWidth="3.6" />
      <g mask={`url(#${bodyId})`}>
        <circle
          {...ring}
          className="worm-segments"
          stroke="#8f4350"
          strokeOpacity="0.4"
          strokeWidth="3.6"
          strokeLinecap="butt"
        />
      </g>
      <circle {...ring} className="worm-band" stroke="#f0c3bb" strokeOpacity="0.85" strokeWidth="3.9" />
      <circle {...ring} className="worm-head" stroke="#b4626f" strokeWidth="4.5" />
    </svg>
  )
}

/** Crumbs of earth kicked loose where the worm breaks the surface. */
function SoilCrumbs({ x = 0, y = 0 }) {
  const crumbs = [
    { dx: 0, r: 1.5, delay: '0s', drift: '7px' },
    { dx: 7, r: 1.1, delay: '0.35s', drift: '-5px' },
    { dx: 14, r: 1.8, delay: '0.75s', drift: '4px' },
    { dx: 21, r: 1.2, delay: '1.15s', drift: '-7px' },
  ]
  return (
    <g transform={`translate(${x} ${y})`}>
      {crumbs.map((c) => (
        <circle
          key={c.dx}
          cx={c.dx}
          cy={0}
          r={c.r}
          fill="#8a5c3d"
          className="animate-crumb"
          style={{ animationDelay: c.delay, '--crumb-x': c.drift }}
        />
      ))}
    </g>
  )
}

/**
 * The waiting indicator: a flat capsule of topsoil with the worm burrowing
 * through it, kicking crumbs up where it breaks the surface. Deliberately slim
 * so the same component works as a page-level wait and inside a small panel --
 * `className` sets the size, and the strokes scale with the short viewBox.
 */
export function WormBurrowScene({ className = 'h-5 w-40', duration = '2.6s' }) {
  const uid = useId().replace(/:/g, '')
  const soilId = `soil-${uid}`
  const clipId = `clip-${uid}`
  const d = burrowPath({ from: -8, to: 168, y: 13, amplitude: 4.5, period: 44 })

  return (
    <svg
      viewBox="0 0 160 20"
      className={className}
      preserveAspectRatio="none"
      role="presentation"
      aria-hidden="true"
    >
      <defs>
        <linearGradient id={soilId} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="#8a5c3d" />
          <stop offset="100%" stopColor="#3f2b20" />
        </linearGradient>
        <clipPath id={clipId}>
          <rect x="0" y="0" width="160" height="20" rx="10" />
        </clipPath>
      </defs>

      <g clipPath={`url(#${clipId})`}>
        <rect x="0" y="0" width="160" height="20" fill={`url(#${soilId})`} />
        {/* Grit, so the strip does not read as flat paint. */}
        <g fill="#271a14" opacity="0.25">
          <ellipse cx="26" cy="17" rx="4" ry="1.6" />
          <ellipse cx="96" cy="18" rx="5" ry="1.6" />
          <circle cx="62" cy="5" r="1.1" />
          <circle cx="132" cy="6" r="1" />
        </g>
        {/* The open tunnel, then the worm travelling it. */}
        <path
          d={d}
          pathLength={300}
          fill="none"
          stroke="#271a14"
          strokeOpacity="0.32"
          strokeWidth="6"
          strokeLinecap="round"
        />
        <Worm d={d} scale={0.44} duration={duration} />
      </g>

      {/* Surface crust and the soil it throws up. */}
      <path d="M0 3.5 H160" stroke="#3f2b20" strokeOpacity="0.3" strokeWidth="1" />
      <SoilCrumbs x={70} y={3} />
    </svg>
  )
}

/** A scarecrow, for the page that cannot be found. */
export function Scarecrow({ className = 'h-40 w-40' }) {
  return (
    <svg viewBox="0 0 120 140" className={className} role="presentation" aria-hidden="true">
      {/* Post and crossbar. */}
      <path d="M60 60 V132" stroke="#6f4833" strokeWidth="6" strokeLinecap="round" />
      <path d="M20 68 H100" stroke="#6f4833" strokeWidth="5" strokeLinecap="round" />

      {/* Shirt, flapping a little. */}
      <g className="animate-sway" style={{ transformOrigin: '60px 64px' }}>
        <path
          d="M38 62 L60 56 L82 62 L78 104 Q60 110 42 104 Z"
          fill="#53aa74"
          stroke="#1c5a36"
          strokeWidth="1.6"
          strokeLinejoin="round"
        />
        <path d="M46 72 H74 M46 82 H74" stroke="#1c5a36" strokeOpacity="0.35" strokeWidth="1.2" />
        {/* Straw poking out of the cuffs. */}
        <g stroke="#edc062" strokeWidth="1.8" strokeLinecap="round">
          <path d="M22 68 l-6 4 M22 68 l-7 -1 M98 68 l6 4 M98 68 l7 -1" />
        </g>
      </g>

      {/* Head and hat. */}
      <g className="animate-sway-slow" style={{ transformOrigin: '60px 56px' }}>
        <circle cx="60" cy="42" r="15" fill="#f4da97" stroke="#bc661a" strokeWidth="1.6" />
        <circle cx="54" cy="40" r="2" fill="#3f2b20" />
        <circle cx="66" cy="40" r="2" fill="#3f2b20" />
        <path d="M53 50 Q60 55 67 50" stroke="#3f2b20" strokeWidth="1.6" fill="none" strokeLinecap="round" />
        <path
          d="M34 30 Q60 36 86 30 Q78 26 76 18 Q60 12 44 18 Q42 26 34 30 Z"
          fill="#d9871f"
          stroke="#7f3a19"
          strokeWidth="1.6"
          strokeLinejoin="round"
        />
      </g>

      {/* Ground. */}
      <path d="M12 132 Q60 126 108 132" stroke="#6f4833" strokeOpacity="0.4" strokeWidth="3" fill="none" strokeLinecap="round" />
    </svg>
  )
}

/** Weather turning over the field, for server-side failures. */
export function StormCloud({ className = 'h-40 w-40' }) {
  return (
    <svg viewBox="0 0 120 140" className={className} role="presentation" aria-hidden="true">
      <g className="animate-float">
        <path
          d="M30 60 Q18 60 18 48 Q18 36 32 36 Q36 20 54 22 Q70 20 76 34 Q94 32 96 48 Q98 60 84 60 Z"
          fill="#9ba7a1"
          stroke="#5c6762"
          strokeWidth="1.6"
          strokeLinejoin="round"
        />
      </g>
      {/* Rain on the crop. */}
      <g stroke="#7dc3d4" strokeWidth="2.4" strokeLinecap="round">
        {[
          [34, 0],
          [48, 0.4],
          [62, 0.8],
          [76, 0.2],
          [90, 0.6],
        ].map(([x, delay]) => (
          <path
            key={x}
            d={`M${x} 66 l-3 12`}
            className="animate-pulse-soft"
            style={{ animationDelay: `${-delay}s` }}
          />
        ))}
      </g>
      {/* A bolt over the back field. */}
      <path d="M58 64 L50 86 H60 L52 108 L72 82 H62 L70 64 Z" fill="#edc062" stroke="#bc661a" strokeWidth="1.2" strokeLinejoin="round" />
      {/* Flattened crop. */}
      <g stroke="#318d56" strokeWidth="2" strokeLinecap="round" fill="none">
        <path d="M22 130 Q26 118 22 110" />
        <path d="M36 130 Q42 120 38 112" />
        <path d="M84 130 Q78 120 82 112" />
        <path d="M98 130 Q94 118 98 110" />
      </g>
      <path d="M10 131 H110" stroke="#6f4833" strokeOpacity="0.45" strokeWidth="3" strokeLinecap="round" />
    </svg>
  )
}

/** A shut field gate, for anything the signed-in user may not walk into. */
export function FieldGate({ className = 'h-40 w-40' }) {
  return (
    <svg viewBox="0 0 120 140" className={className} role="presentation" aria-hidden="true">
      <g stroke="#6f4833" strokeWidth="5" strokeLinecap="round" fill="none">
        <path d="M22 44 V130 M98 44 V130" />
      </g>
      <g stroke="#8a5c3d" strokeWidth="6" strokeLinecap="round" fill="none">
        <path d="M24 60 H96 M24 80 H96 M24 100 H96" />
        <path d="M26 102 L94 60" strokeWidth="5" />
      </g>
      {/* Padlock on the latch. */}
      <g transform="translate(52 78)">
        <rect x="0" y="6" width="18" height="14" rx="3" fill="#d9871f" stroke="#7f3a19" strokeWidth="1.4" />
        <path d="M4 6 V3 A5 5 0 0 1 14 3 V6" fill="none" stroke="#7f3a19" strokeWidth="2" />
      </g>
      <path d="M8 131 H112" stroke="#6f4833" strokeOpacity="0.45" strokeWidth="3" strokeLinecap="round" />
      <g className="animate-sway" style={{ transformOrigin: '106px 130px' }}>
        <path d="M106 130 V116" stroke="#318d56" strokeWidth="2" strokeLinecap="round" />
        <path d="M106 122 C 112 120, 114 114, 106.5 115" fill="#53aa74" />
      </g>
    </svg>
  )
}

/** An unplanted plot, for empty states. */
export function FallowPlot({ className = 'h-14 w-14' }) {
  return (
    <svg viewBox="0 0 48 48" className={className} role="presentation" aria-hidden="true">
      <rect x="4" y="18" width="40" height="22" rx="5" fill="#f0e6da" stroke="#cbab86" strokeWidth="1.5" />
      <g stroke="#b58a60" strokeWidth="1.4" strokeLinecap="round">
        <path d="M10 24 H38 M10 30 H38 M10 36 H38" />
      </g>
      {/* One volunteer seedling in an otherwise bare bed. */}
      <g className="animate-sway" style={{ transformOrigin: '24px 30px' }}>
        <path d="M24 30 V20" stroke="#318d56" strokeWidth="1.8" strokeLinecap="round" />
        <path d="M24 24 C 18 22, 17 16, 23.5 17" fill="#53aa74" />
        <path d="M24 21 C 30 19, 31 13, 24.5 14" fill="#86c89e" />
      </g>
    </svg>
  )
}

/** The brand leaf, shared by the sidebar, the login screen and error pages. */
export function LeafMark({ className = 'h-5 w-5' }) {
  return (
    <svg viewBox="0 0 24 24" className={className} fill="none" stroke="currentColor" strokeWidth="1.9">
      <path d="M4 20c0-8 6-14 16-15 0 10-5 16-13 16H4z" strokeLinejoin="round" />
      <path d="M8 20c2-5 5-8 9-10" strokeLinecap="round" />
    </svg>
  )
}

/** Clouds drifting across the top of a full-page scene. */
function DriftingClouds() {
  return (
    <div className="pointer-events-none absolute inset-x-0 top-0 h-56 overflow-hidden">
      {[
        { top: '12%', size: 'h-16 w-40', dur: '46s', delay: '0s', opacity: 'opacity-70' },
        { top: '34%', size: 'h-12 w-28', dur: '62s', delay: '-18s', opacity: 'opacity-50' },
        { top: '6%', size: 'h-10 w-24', dur: '78s', delay: '-40s', opacity: 'opacity-40' },
      ].map((c) => (
        <div
          key={c.dur}
          className={`absolute animate-drift rounded-full bg-white blur-xl ${c.size} ${c.opacity}`}
          style={{ top: c.top, animationDuration: c.dur, animationDelay: c.delay }}
        />
      ))}
    </div>
  )
}

/**
 * The frame every full-page state stands in: sky at the top, a hedgerow and
 * hills on the horizon, worked soil along the bottom with a worm in it. The
 * 404, the error pages and the boot screen all wear this, which is what makes
 * them read as the same farm.
 */
export function FieldFrame({ children, embedded = false }) {
  return (
    <div
      className={`relative flex flex-col items-center justify-center overflow-hidden px-4 py-12 ${
        // Embedded frames sit inside the app shell, which already provides the
        // page chrome, so they take a panel's height instead of the viewport's.
        embedded
          ? 'min-h-[68vh] rounded-3xl border border-soil-200/70 shadow-apple'
          : 'min-h-screen'
      }`}
    >
      {/* Sky */}
      <div className="pointer-events-none absolute inset-0 bg-gradient-to-b from-sky-50 via-foundry-50/60 to-soil-50" />
      <DriftingClouds />

      {/* Sun low over the field */}
      <div className="pointer-events-none absolute -right-16 top-10 h-48 w-48 animate-float rounded-full bg-harvest-200/50 blur-3xl" />

      {/* Rolling ground behind the content */}
      <svg
        viewBox="0 0 1200 240"
        preserveAspectRatio="none"
        className="pointer-events-none absolute inset-x-0 bottom-0 h-52 w-full sm:h-64"
        role="presentation"
        aria-hidden="true"
      >
        <path d="M0 96 Q 200 48 420 86 T 820 72 T 1200 104 V240 H0 Z" fill="#b7e0c5" fillOpacity="0.55" />
        <path d="M0 132 Q 260 96 540 126 T 1000 118 T 1200 140 V240 H0 Z" fill="#86c89e" fillOpacity="0.5" />
        <path d="M0 168 Q 300 142 620 164 T 1200 158 V240 H0 Z" fill="#53aa74" fillOpacity="0.38" />
      </svg>

      {/* Content */}
      <div className="relative z-10 w-full max-w-xl animate-fade-up text-center">{children}</div>

    </div>
  )
}
