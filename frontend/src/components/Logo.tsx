// PBCIO 橙色品牌标记。
// color 为默认品牌色，solid 为橙色剪影，mono 跟随 currentColor。
interface LogoProps {
  className?: string
  size?: number
  style?: React.CSSProperties
  variant?: 'color' | 'solid' | 'mono'
}

const ORANGE = '#FF9A1F'
const ORANGE_LIGHT = '#FFC46B'
const LEAF = '#43A047'
const STEM = '#7A4A1E'

export function Logo({ className, size = 32, style, variant = 'color' }: LogoProps) {
  if (variant !== 'color') {
    const fill = variant === 'solid' ? ORANGE : 'currentColor'
    return (
      <svg
        viewBox="0 0 64 64"
        width={size}
        height={size}
        className={className}
        style={style}
        role="img"
        aria-label="PBCIO"
      >
        <circle cx="31" cy="39" r="19" fill={fill} />
        <rect x="29.4" y="14" width="3.2" height="12" rx="1.6" fill={fill} />
        <ellipse cx="40" cy="17" rx="11" ry="5" fill={fill} transform="rotate(-28 40 17)" />
      </svg>
    )
  }
  return (
    <svg
      viewBox="0 0 64 64"
      width={size}
      height={size}
      className={className}
      style={style}
      role="img"
      aria-label="PBCIO"
    >
      <circle cx="31" cy="39" r="19" fill={ORANGE} />
      <ellipse cx="23" cy="31" rx="6.5" ry="4" fill={ORANGE_LIGHT} />
      <rect x="29.4" y="14" width="3.2" height="12" rx="1.6" fill={STEM} />
      <ellipse cx="40" cy="17" rx="11" ry="5" fill={LEAF} transform="rotate(-28 40 17)" />
    </svg>
  )
}
