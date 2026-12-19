# See speed along a trip

Select a trip and tap or click its route to see the speed and time of the GPS reading assigned to that section. The time is the recording time, not an exact estimate of when you passed the spot. Grey means there was no speed reading.

This is off until you turn it on: **⋮ → Settings → Colour routes by speed**. When it's off, a trip uses the person's own color. Leave the speed limits field empty for a gradient from green to red based on the fastest reading in view. With several trips on screen, they share the same scale.

For fixed colours, enter four increasing whole numbers in km/h, for example **30, 55, 80, 130**. Each limit is included in its band: green through 30, yellow through 55, orange through 80, red through 130 and violet above 130. These colours do not indicate road speed limits.

A dashboard can also supply defaults. Personal settings take precedence. The legend and popup follow your display units.

```yaml
type: custom:people-map-card
speed_zones_kmh: [30, 55, 80, 130]
```

Posted speed limits are separate and are not fetched by this version. The existing family speeding threshold and driving reports are unchanged. Colours are drawn from recorded data without any additional network lookup.
