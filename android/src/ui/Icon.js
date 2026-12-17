// Icons drawn from plain Views, so the app needs no icon font or SVG library.
// Every glyph is built inside a square box and scales from the `size` prop, which
// keeps the optical weight even when a glyph is used at 15pt or 40pt.
import { View } from 'react-native';

export function Icon({ name, size = 26, color = '#000', filled = false }) {
  const g = { S: size, w: Math.max(1.6, size * 0.075), color, filled };
  const draw = GLYPH[name];
  return (
    <View style={{ width: size, height: size, alignItems: 'center', justifyContent: 'center' }}>
      {draw ? draw(g) : null}
    </View>
  );
}

const GLYPH = {
  // A lens — a square with two opposite corners fully rounded — so the points sit
  // top-right and bottom-left. The midrib runs along that same diagonal.
  leaf: ({ S, w, color, filled }) => (
    <View style={{ width: S, height: S, alignItems: 'center', justifyContent: 'center' }}>
      <View
        style={{
          width: S * 0.64, height: S * 0.64,
          borderTopLeftRadius: S * 0.64, borderBottomRightRadius: S * 0.64,
          borderTopRightRadius: 0, borderBottomLeftRadius: 0,
          borderWidth: filled ? 0 : w, borderColor: color,
          backgroundColor: filled ? color : 'transparent',
        }}
      />
      {!filled && (
        <View
          style={{
            position: 'absolute', width: w, height: S * 0.62,
            backgroundColor: color, borderRadius: w,
            transform: [{ rotate: '45deg' }],
          }}
        />
      )}
    </View>
  ),

  // Three bars rising left to right — the growth stages.
  stages: ({ S, w, color }) => (
    <View style={{ flexDirection: 'row', alignItems: 'flex-end', height: S * 0.66 }}>
      {[0.36, 0.64, 0.95].map((h, i) => (
        <View
          key={i}
          style={{
            width: w * 1.7, height: S * 0.66 * h, backgroundColor: color,
            borderRadius: w, marginLeft: i ? S * 0.12 : 0,
          }}
        />
      ))}
    </View>
  ),

  // An exclamation inside a ring.
  alert: ({ S, w, color }) => (
    <View
      style={{
        width: S * 0.8, height: S * 0.8, borderRadius: S * 0.4,
        borderWidth: w, borderColor: color, alignItems: 'center', justifyContent: 'center',
      }}
    >
      <View style={{ width: w, height: S * 0.24, backgroundColor: color, borderRadius: w, marginBottom: S * 0.06 }} />
      <View style={{ width: w * 1.1, height: w * 1.1, borderRadius: w, backgroundColor: color }} />
    </View>
  ),

  // A rounded speech bubble with a tail at the bottom left.
  chat: ({ S, w, color, filled }) => (
    <View style={{ width: S, height: S, alignItems: 'center', justifyContent: 'center' }}>
      <View
        style={{
          width: S * 0.82, height: S * 0.66, borderRadius: S * 0.22,
          borderWidth: filled ? 0 : w, borderColor: color,
          backgroundColor: filled ? color : 'transparent',
          marginBottom: S * 0.12,
        }}
      />
      <View
        style={{
          position: 'absolute', bottom: S * 0.09, left: S * 0.28,
          width: S * 0.18, height: S * 0.18,
          backgroundColor: filled ? color : 'transparent',
          borderLeftWidth: filled ? 0 : w, borderBottomWidth: filled ? 0 : w, borderColor: color,
          borderBottomLeftRadius: w,
        }}
      />
    </View>
  ),

  // Head over shoulders, the shoulders clipped to a dome.
  person: ({ S, w, color, filled }) => (
    <View style={{ width: S, height: S, alignItems: 'center', paddingTop: S * 0.13 }}>
      <View
        style={{
          width: S * 0.34, height: S * 0.34, borderRadius: S * 0.17,
          borderWidth: filled ? 0 : w, borderColor: color,
          backgroundColor: filled ? color : 'transparent',
        }}
      />
      <View style={{ width: S * 0.74, height: S * 0.32, overflow: 'hidden', marginTop: S * 0.08 }}>
        <View
          style={{
            width: S * 0.74, height: S * 0.66, borderRadius: S * 0.37,
            borderWidth: filled ? 0 : w, borderColor: color,
            backgroundColor: filled ? color : 'transparent',
          }}
        />
      </View>
    </View>
  ),

  // Two borders on a rotated square make a crisp chevron at any size.
  chevron: ({ S, w, color }) => (
    <View
      style={{
        width: S * 0.32, height: S * 0.32,
        borderTopWidth: w, borderRightWidth: w, borderColor: color,
        transform: [{ rotate: '45deg' }, { translateX: -S * 0.04 }, { translateY: S * 0.04 }],
      }}
    />
  ),

  chevronDown: ({ S, w, color }) => (
    <View
      style={{
        width: S * 0.32, height: S * 0.32,
        borderTopWidth: w, borderRightWidth: w, borderColor: color,
        transform: [{ rotate: '135deg' }, { translateY: -S * 0.05 }],
      }}
    />
  ),

  back: ({ S, w, color }) => (
    <View
      style={{
        width: S * 0.34, height: S * 0.34,
        borderTopWidth: w, borderLeftWidth: w, borderColor: color,
        transform: [{ rotate: '-45deg' }, { translateX: S * 0.05 }],
      }}
    />
  ),

  check: ({ S, w, color }) => (
    <View
      style={{
        width: S * 0.46, height: S * 0.24,
        borderBottomWidth: w, borderLeftWidth: w, borderColor: color,
        transform: [{ rotate: '-45deg' }, { translateY: -S * 0.05 }],
      }}
    />
  ),

  close: ({ S, w, color }) => (
    <View style={{ width: S * 0.54, height: S * 0.54, alignItems: 'center', justifyContent: 'center' }}>
      {['45deg', '-45deg'].map((r) => (
        <View
          key={r}
          style={{
            position: 'absolute', width: S * 0.54, height: w, backgroundColor: color,
            borderRadius: w, transform: [{ rotate: r }],
          }}
        />
      ))}
    </View>
  ),

  plus: ({ S, w, color }) => (
    <View style={{ width: S * 0.56, height: S * 0.56, alignItems: 'center', justifyContent: 'center' }}>
      <View style={{ position: 'absolute', width: S * 0.56, height: w, backgroundColor: color, borderRadius: w }} />
      <View style={{ position: 'absolute', width: w, height: S * 0.56, backgroundColor: color, borderRadius: w }} />
    </View>
  ),

  search: ({ S, w, color }) => (
    <View style={{ width: S, height: S, alignItems: 'center', justifyContent: 'center' }}>
      <View
        style={{
          width: S * 0.52, height: S * 0.52, borderRadius: S * 0.26,
          borderWidth: w, borderColor: color,
          transform: [{ translateX: -S * 0.06 }, { translateY: -S * 0.06 }],
        }}
      />
      <View
        style={{
          position: 'absolute', width: w, height: S * 0.28, backgroundColor: color, borderRadius: w,
          right: S * 0.19, bottom: S * 0.11, transform: [{ rotate: '-45deg' }],
        }}
      />
    </View>
  ),

  camera: ({ S, w, color }) => (
    <View style={{ width: S, height: S, alignItems: 'center', justifyContent: 'center' }}>
      <View
        style={{
          position: 'absolute', top: S * 0.13, width: S * 0.3, height: S * 0.12,
          borderTopLeftRadius: w * 2, borderTopRightRadius: w * 2,
          borderWidth: w, borderBottomWidth: 0, borderColor: color,
        }}
      />
      <View
        style={{
          width: S * 0.84, height: S * 0.56, borderRadius: S * 0.16,
          borderWidth: w, borderColor: color, alignItems: 'center', justifyContent: 'center',
          marginTop: S * 0.14,
        }}
      >
        <View style={{ width: S * 0.26, height: S * 0.26, borderRadius: S * 0.13, borderWidth: w, borderColor: color }} />
      </View>
    </View>
  ),

  image: ({ S, w, color }) => (
    <View
      style={{
        width: S * 0.8, height: S * 0.66, borderRadius: S * 0.14,
        borderWidth: w, borderColor: color, overflow: 'hidden', justifyContent: 'flex-end',
      }}
    >
      <View
        style={{
          position: 'absolute', top: S * 0.07, left: S * 0.09,
          width: S * 0.12, height: S * 0.12, borderRadius: S * 0.06, backgroundColor: color,
        }}
      />
      <View
        style={{
          width: S * 0.4, height: S * 0.4, backgroundColor: color, borderRadius: w,
          transform: [{ rotate: '45deg' }], marginBottom: -S * 0.22, marginLeft: S * 0.15,
        }}
      />
    </View>
  ),

  // Four-point sparkle — the cue for anything the model wrote.
  spark: ({ S, color }) => (
    <View style={{ width: S, height: S, alignItems: 'center', justifyContent: 'center' }}>
      <Star S={S * 0.8} color={color} />
      <View style={{ position: 'absolute', top: 0, right: 0 }}>
        <Star S={S * 0.3} color={color} />
      </View>
    </View>
  ),

  // A cog: a thick ring with teeth placed radially around it. Crossed bars through
  // the centre would read as an asterisk — which is what the sun above already is.
  gear: ({ S, w, color }) => (
    <View style={{ width: S, height: S, alignItems: 'center', justifyContent: 'center' }}>
      {[0, 45, 90, 135, 180, 225, 270, 315].map((r) => (
        <View
          key={r}
          style={{
            position: 'absolute', width: S, height: S,
            alignItems: 'center',
            transform: [{ rotate: r + 'deg' }],
          }}
          pointerEvents="none"
        >
          <View
            style={{
              width: S * 0.16, height: S * 0.2,
              backgroundColor: color, borderRadius: S * 0.04,
            }}
          />
        </View>
      ))}
      <View
        style={{
          width: S * 0.66, height: S * 0.66, borderRadius: S * 0.33,
          borderWidth: S * 0.13, borderColor: color,
        }}
      />
    </View>
  ),

  key: ({ S, w, color }) => (
    <View style={{ width: S, height: S, alignItems: 'center', justifyContent: 'center' }}>
      <View
        style={{
          width: S * 0.36, height: S * 0.36, borderRadius: S * 0.18,
          borderWidth: w, borderColor: color, marginRight: S * 0.36,
        }}
      />
      <View
        style={{
          position: 'absolute', width: S * 0.4, height: w, backgroundColor: color,
          borderRadius: w, right: S * 0.1,
        }}
      />
      <View
        style={{
          position: 'absolute', width: w, height: S * 0.15, backgroundColor: color,
          borderRadius: w, right: S * 0.16, top: S * 0.5,
        }}
      />
    </View>
  ),

  // A filled teardrop. An outlined shape with three rounded corners and one sharp
  // one renders as a blob on Android, so this one is solid.
  drop: ({ S, color }) => (
    <View style={{ width: S, height: S, alignItems: 'center', justifyContent: 'center' }}>
      <View
        style={{
          width: S * 0.56, height: S * 0.56,
          backgroundColor: color,
          borderTopLeftRadius: 0,
          borderTopRightRadius: S * 0.28,
          borderBottomLeftRadius: S * 0.28,
          borderBottomRightRadius: S * 0.28,
          // Clockwise 45° carries the sharp top-left corner to the top, so the
          // teardrop points up. Anti-clockwise would aim it off to the left.
          transform: [{ rotate: '45deg' }],
        }}
      />
    </View>
  ),

  // A four-legged animal in silhouette — body, head, legs. Reads as livestock at
  // tab-bar size far better than any attempt at a recognisable cow's face.
  livestock: ({ S, w, color }) => (
    <View style={{ width: S, height: S, alignItems: 'center', justifyContent: 'center' }}>
      <View style={{ width: S * 0.86, height: S * 0.6 }}>
        <View
          style={{
            position: 'absolute', left: 0, top: S * 0.1,
            width: S * 0.52, height: S * 0.3, borderRadius: S * 0.1,
            backgroundColor: color,
          }}
        />
        <View
          style={{
            position: 'absolute', right: 0, top: 0,
            width: S * 0.26, height: S * 0.24, borderRadius: S * 0.07,
            backgroundColor: color,
          }}
        />
        <View
          style={{
            position: 'absolute', right: S * 0.21, top: S * 0.14,
            width: S * 0.16, height: S * 0.12, backgroundColor: color,
          }}
        />
        {[0.04, 0.2, 0.34, 0.48].map((x) => (
          <View
            key={x}
            style={{
              position: 'absolute', left: S * x, top: S * 0.36,
              width: w * 1.3, height: S * 0.24, borderRadius: w, backgroundColor: color,
            }}
          />
        ))}
      </View>
    </View>
  ),

  // A beaker with liquid in it. Composed from plain rectangles: a border-built
  // trapezoid collapses to a triangle in React Native, so the conical shape is
  // not worth chasing at 24pt.
  flask: ({ S, w, color }) => (
    <View style={{ width: S, height: S, alignItems: 'center', justifyContent: 'center' }}>
      <View style={{ width: S * 0.62, height: w, backgroundColor: color, borderRadius: w }} />
      <View
        style={{
          width: S * 0.46, height: S * 0.58,
          borderWidth: w, borderTopWidth: 0, borderColor: color,
          borderBottomLeftRadius: S * 0.1, borderBottomRightRadius: S * 0.1,
          justifyContent: 'flex-end', overflow: 'hidden',
        }}
      >
        <View style={{ height: S * 0.22, backgroundColor: color }} />
      </View>
    </View>
  ),

  // A sheet of paper with ruled lines — schemes, forms, paperwork.
  doc: ({ S, w, color }) => (
    <View
      style={{
        width: S * 0.62, height: S * 0.8, borderRadius: S * 0.08,
        borderWidth: w, borderColor: color,
        paddingHorizontal: S * 0.1, paddingTop: S * 0.14,
      }}
    >
      {[0.34, 0.34, 0.2].map((len, i) => (
        <View
          key={i}
          style={{
            width: S * len, height: w, backgroundColor: color,
            borderRadius: w, marginBottom: S * 0.09,
          }}
        />
      ))}
    </View>
  ),

  // Two cards side by side at different heights — a comparison.
  compare: ({ S, w, color }) => (
    <View style={{ flexDirection: 'row', alignItems: 'flex-end', height: S * 0.72 }}>
      <View
        style={{
          width: S * 0.3, height: S * 0.5, borderRadius: S * 0.06,
          borderWidth: w, borderColor: color, marginRight: S * 0.1,
        }}
      />
      <View
        style={{
          width: S * 0.3, height: S * 0.72, borderRadius: S * 0.06,
          backgroundColor: color,
        }}
      />
    </View>
  ),

  // A bulb over its base — an idea worth testing.
  bulb: ({ S, w, color }) => (
    <View style={{ width: S, height: S, alignItems: 'center', justifyContent: 'center' }}>
      <View
        style={{
          width: S * 0.5, height: S * 0.5, borderRadius: S * 0.25,
          borderWidth: w, borderColor: color,
        }}
      />
      <View style={{ width: S * 0.26, height: w, backgroundColor: color, marginTop: S * 0.05, borderRadius: w }} />
      <View style={{ width: S * 0.18, height: w, backgroundColor: color, marginTop: S * 0.05, borderRadius: w }} />
    </View>
  ),

  // A bank-note stack for loans and subsidies.
  money: ({ S, w, color }) => (
    <View style={{ width: S, height: S, alignItems: 'center', justifyContent: 'center' }}>
      <View
        style={{
          width: S * 0.82, height: S * 0.5, borderRadius: S * 0.08,
          borderWidth: w, borderColor: color,
          alignItems: 'center', justifyContent: 'center',
        }}
      >
        <View style={{ width: S * 0.2, height: S * 0.2, borderRadius: S * 0.1, borderWidth: w, borderColor: color }} />
      </View>
      <View style={{ width: S * 0.6, height: w, backgroundColor: color, borderRadius: w, marginTop: S * 0.07 }} />
    </View>
  ),

  pin: ({ S, w, color }) => (
    <View style={{ width: S, height: S, alignItems: 'center', justifyContent: 'center' }}>
      <View
        style={{
          width: S * 0.5, height: S * 0.5, borderRadius: S * 0.25,
          borderWidth: w, borderColor: color, marginBottom: S * 0.02,
        }}
      />
      <View
        style={{
          width: 0, height: 0, backgroundColor: 'transparent',
          borderLeftWidth: S * 0.15, borderRightWidth: S * 0.15,
          borderTopWidth: S * 0.2,
          borderLeftColor: 'transparent', borderRightColor: 'transparent',
          borderTopColor: color,
          marginTop: -S * 0.04,
        }}
      />
    </View>
  ),

  // A sun for literal sunlight. The sparkle below is reserved for "the model wrote
  // this", so the two ideas never share a glyph.
  sun: ({ S, w, color }) => (
    <View style={{ width: S, height: S, alignItems: 'center', justifyContent: 'center' }}>
      {[0, 45, 90, 135].map((r) => (
        <View
          key={r}
          style={{
            position: 'absolute', width: w, height: S * 0.96, backgroundColor: color,
            borderRadius: w, transform: [{ rotate: r + 'deg' }],
          }}
        />
      ))}
      <View
        style={{
          width: S * 0.56, height: S * 0.56, borderRadius: S * 0.28,
          backgroundColor: color,
        }}
      />
      <View
        style={{
          position: 'absolute', width: S * 0.42, height: S * 0.42,
          borderRadius: S * 0.21, borderWidth: w, borderColor: color,
          backgroundColor: 'transparent',
        }}
      />
    </View>
  ),
};

// A four-point star. The crossing bars are kept thin — at 0.3 of the box they
// read as a fat plus sign rather than a sparkle.
function Star({ S, color }) {
  return (
    <View style={{ width: S, height: S, alignItems: 'center', justifyContent: 'center' }}>
      {[0, 90].map((r) => (
        <View
          key={r}
          style={{
            position: 'absolute', width: S * 0.16, height: S,
            backgroundColor: color, borderRadius: S * 0.08,
            transform: [{ rotate: r + 'deg' }],
          }}
        />
      ))}
      <View
        style={{
          width: S * 0.42, height: S * 0.42, borderRadius: S * 0.1,
          backgroundColor: color, transform: [{ rotate: '45deg' }],
        }}
      />
    </View>
  );
}
