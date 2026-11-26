// Illustrated stand-ins for the showcase photos. Each scene is replaced by a real image
// when the matching file exists in frontend/public/showcase/ (see ScrollStoryHero).

function seeded(seed) {
  let value = seed
  return () => {
    value = (value * 9301 + 49297) % 233280
    return value / 233280
  }
}

function cityLights(seed, count, x0, x1, y0, y1) {
  const random = seeded(seed)
  return Array.from({ length: count }, (_, i) => {
    const x = x0 + random() * (x1 - x0)
    const height = 40 + random() * (y1 - y0 - 40)
    return { key: i, x, y: y1 - height, width: 18 + random() * 40, height, lit: random() }
  })
}

export function ExteriorScene({ className }) {
  return (
    <svg className={className} viewBox="0 0 1600 900" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
      <defs>
        <linearGradient id="ext-sky" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#0a1222" />
          <stop offset="0.6" stopColor="#25304a" />
          <stop offset="1" stopColor="#6d5866" />
        </linearGradient>
        <linearGradient id="ext-glass" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#f7d49a" />
          <stop offset="1" stopColor="#c27b3a" />
        </linearGradient>
      </defs>
      <rect width="1600" height="900" fill="url(#ext-sky)" />
      {[[180, 90], [420, 160], [760, 70], [1120, 130], [1380, 60], [1500, 190], [300, 230]].map(([x, y]) => (
        <circle key={`${x}-${y}`} cx={x} cy={y} r="1.6" fill="#f4efe4" opacity="0.7" />
      ))}
      <path d="M0 640 Q300 560 620 610 T1200 590 T1600 620 V900 H0Z" fill="#101a16" />
      <rect x="0" y="720" width="1600" height="180" fill="#0b0f0d" />
      {/* Cantilevered upper floor */}
      <rect x="540" y="318" width="750" height="16" fill="#e9e4da" />
      <rect x="560" y="334" width="700" height="128" fill="#202326" />
      <rect x="600" y="352" width="620" height="94" fill="url(#ext-glass)" opacity="0.85" />
      {[700, 800, 900, 1000, 1100].map((x) => <rect key={x} x={x} y="352" width="4" height="94" fill="#2a2d30" />)}
      {/* Ground floor with full-height glass */}
      <rect x="400" y="462" width="800" height="12" fill="#e9e4da" />
      <rect x="420" y="474" width="760" height="246" fill="#1a1c1e" />
      <rect x="470" y="492" width="660" height="210" fill="url(#ext-glass)" />
      {[580, 690, 800, 910, 1020].map((x) => <rect key={x} x={x} y="492" width="5" height="210" fill="#2a2d30" />)}
      {[560, 760, 960].map((x) => (
        <g key={x}>
          <line x1={x} y1="492" x2={x} y2="540" stroke="#3a2a1c" strokeWidth="2" />
          <ellipse cx={x} cy="548" rx="22" ry="9" fill="#fff3d6" />
        </g>
      ))}
      <rect x="520" y="620" width="240" height="60" rx="8" fill="#6b4a32" opacity="0.6" />
      <rect x="860" y="600" width="200" height="80" fill="#e8dccb" opacity="0.55" />
      {/* Pool and reflection */}
      <rect x="300" y="742" width="1000" height="58" fill="#12384a" />
      <rect x="470" y="748" width="660" height="22" fill="#f0b874" opacity="0.28" />
      <rect x="300" y="736" width="1000" height="6" fill="#d9d2c4" />
      {/* Trees */}
      {[[220, 600, 90], [310, 640, 60], [1340, 610, 95], [1440, 650, 70]].map(([cx, cy, r]) => (
        <g key={cx}>
          <rect x={cx - 5} y={cy} width="10" height={720 - cy} fill="#0d120f" />
          <circle cx={cx} cy={cy} r={r} fill="#14211b" />
        </g>
      ))}
      {[360, 520, 1080, 1250].map((x) => <circle key={x} cx={x} cy="728" r="3" fill="#ffd89a" />)}
    </svg>
  )
}

export function InteriorScene({ className }) {
  const lights = cityLights(11, 26, 940, 1520, 330, 640)
  return (
    <svg className={className} viewBox="0 0 1600 900" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
      <defs>
        <radialGradient id="int-glow" cx="0.3" cy="0.3" r="0.7">
          <stop offset="0" stopColor="#f3c987" stopOpacity="0.35" />
          <stop offset="1" stopColor="#f3c987" stopOpacity="0" />
        </radialGradient>
      </defs>
      <rect width="1600" height="900" fill="#2b221c" />
      <rect x="0" y="0" width="140" height="900" fill="#4a3526" />
      {Array.from({ length: 9 }, (_, i) => <rect key={i} x={i * 15 + 6} y="0" width="3" height="900" fill="#3b2a1e" />)}
      {/* Window to the city */}
      <rect x="900" y="110" width="650" height="590" fill="#0f1828" />
      {lights.map((b) => (
        <g key={b.key}>
          <rect x={b.x} y={b.y} width={b.width} height={b.height} fill="#17223a" />
          {b.lit > 0.4 && <rect x={b.x + 6} y={b.y + 10} width="5" height="7" fill="#ffd38a" opacity="0.8" />}
          {b.lit > 0.6 && <rect x={b.x + 16} y={b.y + 26} width="5" height="7" fill="#ffd38a" opacity="0.7" />}
        </g>
      ))}
      <rect x="900" y="640" width="650" height="60" fill="#0b2236" />
      {[1060, 1225, 1390].map((x) => <rect key={x} x={x} y="110" width="6" height="590" fill="#1c1611" />)}
      <rect x="890" y="100" width="670" height="12" fill="#1c1611" />
      {/* Floor */}
      <rect x="0" y="700" width="1600" height="200" fill="#3a2b20" />
      <rect x="0" y="700" width="1600" height="4" fill="#5a4330" />
      {/* Pendant lights */}
      {[300, 440, 580].map((x) => (
        <g key={x}>
          <line x1={x} y1="0" x2={x} y2="250" stroke="#1a130e" strokeWidth="3" />
          <path d={`M${x - 34} 290 Q${x} 230 ${x + 34} 290 Z`} fill="#c99a52" />
          <ellipse cx={x} cy="292" rx="34" ry="6" fill="#ffe2a8" />
          <circle cx={x} cy="320" r="70" fill="#ffd48a" opacity="0.12" />
        </g>
      ))}
      {/* Kitchen island and stools */}
      <rect x="160" y="540" width="600" height="20" fill="#efe8dc" />
      <rect x="180" y="560" width="560" height="140" fill="#d8cfc1" />
      <rect x="260" y="500" width="40" height="40" rx="6" fill="#7b8f5a" />
      <rect x="560" y="470" width="14" height="70" fill="#a9a093" />
      {[250, 400, 550].map((x) => (
        <g key={x}>
          <rect x={x} y="600" width="70" height="14" rx="4" fill="#20170f" />
          <rect x={x + 30} y="614" width="8" height="86" fill="#20170f" />
        </g>
      ))}
      {/* Sofa by the window */}
      <rect x="960" y="610" width="440" height="80" rx="18" fill="#6e6258" />
      <rect x="960" y="580" width="440" height="40" rx="16" fill="#7c6f63" />
      <rect x="1020" y="700" width="220" height="16" rx="6" fill="#20170f" opacity="0.5" />
      <rect width="1600" height="900" fill="url(#int-glow)" />
    </svg>
  )
}

export function SkylineScene({ className }) {
  const far = cityLights(23, 40, 0, 1600, 300, 720)
  const near = cityLights(37, 26, 0, 1600, 420, 760)
  return (
    <svg className={className} viewBox="0 0 1600 900" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
      <defs>
        <linearGradient id="sky-dusk" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#141b33" />
          <stop offset="0.55" stopColor="#3d3a5a" />
          <stop offset="0.85" stopColor="#c77d5e" />
        </linearGradient>
      </defs>
      <rect width="1600" height="900" fill="url(#sky-dusk)" />
      {far.map((b) => <rect key={`f${b.key}`} x={b.x} y={b.y} width={b.width} height={760 - b.y} fill="#2a2f4a" opacity="0.8" />)}
      {near.map((b) => (
        <g key={`n${b.key}`}>
          <rect x={b.x} y={b.y} width={b.width + 10} height={780 - b.y} fill="#161a2c" />
          {b.lit > 0.3 && <rect x={b.x + 8} y={b.y + 14} width="5" height="8" fill="#ffd38a" />}
          {b.lit > 0.5 && <rect x={b.x + 20} y={b.y + 40} width="5" height="8" fill="#ffd38a" />}
          {b.lit > 0.7 && <rect x={b.x + 8} y={b.y + 70} width="5" height="8" fill="#ffd38a" />}
        </g>
      ))}
      <rect x="0" y="780" width="1600" height="120" fill="#0d1424" />
      <rect x="0" y="790" width="1600" height="30" fill="#c77d5e" opacity="0.18" />
    </svg>
  )
}

export function AgentFigure({ className }) {
  return (
    <svg className={className} viewBox="0 0 400 600" aria-hidden="true">
      <path d="M40 600 L58 440 Q80 362 200 342 Q320 362 342 440 L360 600 Z" fill="#1c2742" />
      <path d="M168 346 L200 450 L232 346 Z" fill="#f1eee7" />
      <path d="M190 360 L200 452 L210 360 Z" fill="#2d3f66" />
      <path d="M150 352 L200 470 L178 360 Z" fill="#141d33" />
      <path d="M250 352 L200 470 L222 360 Z" fill="#141d33" />
      <rect x="178" y="292" width="44" height="60" rx="16" fill="#c8977a" />
      <ellipse cx="200" cy="240" rx="58" ry="70" fill="#d4a587" />
      <path d="M140 236 Q136 164 200 160 Q266 164 260 234 Q250 196 202 194 Q160 196 140 236 Z" fill="#2a201b" />
      <rect x="276" y="470" width="10" height="34" rx="3" fill="#e3b873" opacity="0.8" />
    </svg>
  )
}
