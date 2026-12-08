/** 久留美（Kurumi）雷达徽标 — 参考 main-force-radar/assets/logo.svg，所有 SVG ID 加 tsp-as- 前缀避免与宿主冲突 */
export function KurumiEmblem({ className = 'h-11 w-11' }: { className?: string }) {
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      viewBox="0 0 256 256"
      className={className}
      aria-hidden="true"
    >
      <defs>
        <linearGradient id="tsp-as-ringGrad" x1="0%" y1="0%" x2="100%" y2="100%">
          <stop offset="0%" stopColor="#ff66b2" />
          <stop offset="52%" stopColor="#b983ff" />
          <stop offset="100%" stopColor="#45d1ff" />
        </linearGradient>
        <radialGradient id="tsp-as-medallionBg" cx="50%" cy="40%" r="62%">
          <stop offset="0%" stopColor="#ffffff" />
          <stop offset="68%" stopColor="#faf3ff" />
          <stop offset="100%" stopColor="#e5d7ff" />
        </radialGradient>
        <linearGradient id="tsp-as-hairGrad" x1="20%" y1="4%" x2="80%" y2="96%">
          <stop offset="0%" stopColor="#ffb0d4" />
          <stop offset="46%" stopColor="#ff74ad" />
          <stop offset="100%" stopColor="#e04686" />
        </linearGradient>
        <linearGradient id="tsp-as-hairDeep" x1="0%" y1="0%" x2="0%" y2="100%">
          <stop offset="0%" stopColor="#cf3c79" />
          <stop offset="100%" stopColor="#8c1f50" />
        </linearGradient>
        <linearGradient id="tsp-as-irisGrad" x1="0%" y1="0%" x2="0%" y2="100%">
          <stop offset="0%" stopColor="#6b184b" />
          <stop offset="35%" stopColor="#c9358c" />
          <stop offset="72%" stopColor="#f269b5" />
          <stop offset="100%" stopColor="#ffd1eb" />
        </linearGradient>
        <clipPath id="tsp-as-leftEyeClip">
          <path d="M 88 126 C 95 123.5, 112 123.5, 120 126.5 L 120 147 L 88 147 Z" />
        </clipPath>
        <clipPath id="tsp-as-rightEyeClip">
          <path d="M 136 126.5 C 144 123.5, 161 123.5, 168 126 L 168 147 L 136 147 Z" />
        </clipPath>
        <linearGradient id="tsp-as-clipGrad" x1="0%" y1="0%" x2="100%" y2="100%">
          <stop offset="0%" stopColor="#b5f2ff" />
          <stop offset="100%" stopColor="#49c2f8" />
        </linearGradient>
        <linearGradient id="tsp-as-sweaterGrad" x1="0%" y1="0%" x2="0%" y2="100%">
          <stop offset="0%" stopColor="#fce39e" />
          <stop offset="100%" stopColor="#e5b85c" />
        </linearGradient>
        <radialGradient id="tsp-as-blushGrad" cx="50%" cy="50%" r="50%">
          <stop offset="0%" stopColor="#ff76a6" stopOpacity="0.52" />
          <stop offset="100%" stopColor="#ff76a6" stopOpacity="0" />
        </radialGradient>
        <linearGradient id="tsp-as-pulseGrad" x1="0%" y1="0%" x2="100%" y2="0%">
          <stop offset="0%" stopColor="#45d1ff" />
          <stop offset="50%" stopColor="#ff66b2" />
          <stop offset="100%" stopColor="#34e8b4" />
        </linearGradient>
        <clipPath id="tsp-as-innerClip">
          <circle cx="128" cy="128" r="82" />
        </clipPath>
      </defs>

      <g strokeLinecap="round">
        <g transform="rotate(-108 128 128)"><line x1="128" y1="15" x2="128" y2="30" stroke="#45d1ff" strokeWidth="2.2" /><rect x="124.2" y="19" width="7.6" height="8" rx="2.2" fill="#45d1ff" /></g>
        <g transform="rotate(-96 128 128)"><line x1="128" y1="10" x2="128" y2="30" stroke="#ff66b2" strokeWidth="2.2" /><rect x="124" y="14" width="8" height="12.5" rx="2.2" fill="#ff66b2" /></g>
        <g transform="rotate(-84 128 128)"><line x1="128" y1="13" x2="128" y2="30" stroke="#45d1ff" strokeWidth="2.2" /><rect x="124.2" y="17" width="7.6" height="9.5" rx="2.2" fill="#45d1ff" /></g>
        <g transform="rotate(-72 128 128)"><line x1="128" y1="8" x2="128" y2="30" stroke="#45d1ff" strokeWidth="2.2" /><rect x="124" y="12" width="8" height="14.5" rx="2.2" fill="#45d1ff" /></g>
        <g transform="rotate(-60 128 128)"><line x1="128" y1="11" x2="128" y2="30" stroke="#ff66b2" strokeWidth="2.2" /><rect x="124" y="15" width="8" height="11.5" rx="2.2" fill="#ff66b2" /></g>
        <g transform="rotate(-48 128 128)"><line x1="128" y1="7" x2="128" y2="30" stroke="#ff5c9e" strokeWidth="2.2" /><rect x="123.8" y="11" width="8.4" height="15.5" rx="2.2" fill="#ff5c9e" /></g>
        <g transform="rotate(-36 128 128)"><line x1="128" y1="12" x2="128" y2="30" stroke="#45d1ff" strokeWidth="2.2" /><rect x="124.2" y="16" width="7.6" height="10.5" rx="2.2" fill="#45d1ff" /></g>
        <g transform="rotate(-24 128 128)"><line x1="128" y1="9" x2="128" y2="30" stroke="#ff66b2" strokeWidth="2.2" /><rect x="124" y="13.5" width="8" height="13" rx="2.2" fill="#ff66b2" /></g>
        <g transform="rotate(-12 128 128)"><line x1="128" y1="13" x2="128" y2="30" stroke="#45d1ff" strokeWidth="2.2" /><rect x="124.2" y="17.5" width="7.6" height="9" rx="2.2" fill="#45d1ff" /></g>
        <g transform="rotate(0 128 128)"><line x1="128" y1="6" x2="128" y2="30" stroke="#ff4d88" strokeWidth="2.4" /><rect x="123.6" y="10" width="8.8" height="16.5" rx="2.4" fill="#ff4d88" /></g>
        <g transform="rotate(12 128 128)"><line x1="128" y1="10" x2="128" y2="30" stroke="#ff66b2" strokeWidth="2.2" /><rect x="124" y="14.5" width="8" height="12" rx="2.2" fill="#ff66b2" /></g>
        <g transform="rotate(24 128 128)"><line x1="128" y1="13" x2="128" y2="30" stroke="#45d1ff" strokeWidth="2.2" /><rect x="124.2" y="17" width="7.6" height="9.5" rx="2.2" fill="#45d1ff" /></g>
        <g transform="rotate(36 128 128)"><line x1="128" y1="8" x2="128" y2="30" stroke="#45d1ff" strokeWidth="2.2" /><rect x="124" y="12" width="8" height="14.5" rx="2.2" fill="#45d1ff" /></g>
        <g transform="rotate(48 128 128)"><line x1="128" y1="11" x2="128" y2="30" stroke="#ff66b2" strokeWidth="2.2" /><rect x="124" y="15" width="8" height="11.5" rx="2.2" fill="#ff66b2" /></g>
        <g transform="rotate(60 128 128)"><line x1="128" y1="9" x2="128" y2="30" stroke="#45d1ff" strokeWidth="2.2" /><rect x="124" y="13.5" width="8" height="13" rx="2.2" fill="#45d1ff" /></g>
        <g transform="rotate(72 128 128)"><line x1="128" y1="12" x2="128" y2="30" stroke="#ff66b2" strokeWidth="2.2" /><rect x="124.2" y="16" width="7.6" height="10.5" rx="2.2" fill="#ff66b2" /></g>
        <g transform="rotate(84 128 128)"><line x1="128" y1="10" x2="128" y2="30" stroke="#45d1ff" strokeWidth="2.2" /><rect x="124" y="14" width="8" height="12.5" rx="2.2" fill="#45d1ff" /></g>
        <g transform="rotate(96 128 128)"><line x1="128" y1="13" x2="128" y2="30" stroke="#ff66b2" strokeWidth="2.2" /><rect x="124.2" y="17.5" width="7.6" height="9" rx="2.2" fill="#ff66b2" /></g>
        <g transform="rotate(108 128 128)"><line x1="128" y1="15" x2="128" y2="30" stroke="#45d1ff" strokeWidth="2.2" /><rect x="124.2" y="19" width="7.6" height="8" rx="2.2" fill="#45d1ff" /></g>
      </g>

      <circle cx="128" cy="128" r="97" fill="#191128" stroke="#35192e" strokeWidth="3.6" />
      <circle cx="128" cy="128" r="90.5" fill="none" stroke="url(#tsp-as-ringGrad)" strokeWidth="4.8" />
      <circle cx="128" cy="128" r="85" fill="none" stroke="rgba(255,255,255,0.22)" strokeWidth="1.2" strokeDasharray="5 5" />
      <circle cx="128" cy="37.5" r="3.2" fill="#ffa3d3" />
      <circle cx="37.5" cy="128" r="3" fill="#45d1ff" />
      <circle cx="218.5" cy="128" r="3" fill="#ff66b2" />

      <circle cx="128" cy="128" r="82" fill="url(#tsp-as-medallionBg)" />
      <g clipPath="url(#tsp-as-innerClip)">
        <circle cx="128" cy="128" r="65" fill="none" stroke="rgba(185,131,255,0.16)" strokeWidth="1.2" />
        <circle cx="128" cy="128" r="46" fill="none" stroke="rgba(255,102,178,0.13)" strokeWidth="1.2" />
        <path
          d="M 128 50 C 82 50, 56 80, 56 126 C 56 150, 62 167, 74 178 C 66 176, 60 173, 55 168 C 62 181, 76 187, 90 184 L 166 184 C 180 187, 194 181, 201 168 C 196 173, 190 176, 182 178 C 194 167, 200 150, 200 126 C 200 80, 174 50, 128 50 Z"
          fill="url(#tsp-as-hairGrad)"
          stroke="#35192e"
          strokeWidth="4.2"
          strokeLinejoin="round"
        />
        <path d="M 84 152 C 95 178, 161 178, 172 152 L 168 185 L 88 185 Z" fill="url(#tsp-as-hairDeep)" />
        <path d="M 78 218 C 83 185, 102 174, 128 174 C 154 174, 173 185, 178 218 Z" fill="url(#tsp-as-sweaterGrad)" stroke="#35192e" strokeWidth="3.8" strokeLinejoin="round" />
        <path d="M 119 161 L 119 180 Q 128 187 137 180 L 137 161 Z" fill="#ffe9df" stroke="#35192e" strokeWidth="3.2" strokeLinejoin="round" />
        <ellipse cx="128" cy="169" rx="8.5" ry="4" fill="#efc3b3" opacity="0.7" />
        <path d="M 118 173 L 98 182 L 114 196 L 128 186 Z" fill="#ffffff" stroke="#35192e" strokeWidth="3.2" strokeLinejoin="round" />
        <path d="M 138 173 L 158 182 L 142 196 L 128 186 Z" fill="#ffffff" stroke="#35192e" strokeWidth="3.2" strokeLinejoin="round" />
        <g stroke="#35192e" strokeWidth="2.8" strokeLinejoin="round">
          <path d="M 126 190 L 119 207 L 124.5 205.5 L 128 194 Z" fill="#e6395c" />
          <path d="M 130 190 L 137 207 L 131.5 205.5 L 128 194 Z" fill="#e6395c" />
          <path d="M 127 188.5 C 118 182.5, 111 187.5, 113 194.5 C 115 199.5, 122 196.5, 127 191.5 Z" fill="#ff4d73" />
          <path d="M 129 188.5 C 138 182.5, 145 187.5, 143 194.5 C 141 199.5, 134 196.5, 129 191.5 Z" fill="#ff4d73" />
          <circle cx="128" cy="190" r="3.9" fill="#d92b52" />
        </g>
        <path d="M 168 125 C 177 124, 178 139, 168 141 Z" fill="#ffebe2" stroke="#35192e" strokeWidth="3.2" strokeLinejoin="round" />
        <path
          d="M 85 118 C 84 148, 100 168, 128 168 C 156 168, 172 148, 171 118 C 170 91, 154 78, 128 78 C 102 78, 86 91, 85 118 Z"
          fill="#fff4ee"
          stroke="#35192e"
          strokeWidth="3.8"
          strokeLinejoin="round"
        />
        <ellipse cx="94" cy="148.5" rx="11.5" ry="6.2" fill="url(#tsp-as-blushGrad)" />
        <ellipse cx="162" cy="148.5" rx="11.5" ry="6.2" fill="url(#tsp-as-blushGrad)" />
        <g>
          <g clipPath="url(#tsp-as-leftEyeClip)">
            <ellipse cx="105" cy="134.5" rx="13.5" ry="12.5" fill="#ffffff" />
            <ellipse cx="106.5" cy="135" rx="10.2" ry="11.2" fill="url(#tsp-as-irisGrad)" />
            <ellipse cx="106.5" cy="135" rx="4.5" ry="5" fill="#7d1c59" opacity="0.65" />
            <ellipse cx="106.5" cy="141.5" rx="7.2" ry="3.6" fill="#ffd9ef" opacity="0.92" />
            <circle cx="101.8" cy="130.5" r="3.2" fill="#ffffff" />
            <circle cx="111.5" cy="139.2" r="1.4" fill="#ffffff" opacity="0.9" />
          </g>
          <path d="M 92.5 129 C 92 141, 98 146, 106 146 C 114 146, 118.5 141, 118.5 129.5" fill="none" stroke="#35192e" strokeWidth="2" strokeLinecap="round" />
          <path d="M 88.5 126.5 C 97 123.5, 111 124, 120 127" fill="none" stroke="#281022" strokeWidth="5.4" strokeLinecap="round" />
        </g>
        <g>
          <g clipPath="url(#tsp-as-rightEyeClip)">
            <ellipse cx="151" cy="134.5" rx="13.5" ry="12.5" fill="#ffffff" />
            <ellipse cx="149.5" cy="135" rx="10.2" ry="11.2" fill="url(#tsp-as-irisGrad)" />
            <ellipse cx="149.5" cy="135" rx="4.5" ry="5" fill="#7d1c59" opacity="0.65" />
            <ellipse cx="149.5" cy="141.5" rx="7.2" ry="3.6" fill="#ffd9ef" opacity="0.92" />
            <circle cx="144.8" cy="130.5" r="3.2" fill="#ffffff" />
            <circle cx="154.5" cy="139.2" r="1.4" fill="#ffffff" opacity="0.9" />
          </g>
          <path d="M 137.5 129.5 C 137.5 141, 142 146, 150 146 C 158 146, 164 141, 163.5 129" fill="none" stroke="#35192e" strokeWidth="2" strokeLinecap="round" />
          <path d="M 136 127 C 145 124, 159 123.5, 167.5 126.5" fill="none" stroke="#281022" strokeWidth="5.4" strokeLinecap="round" />
        </g>
        <path d="M 123.5 154.5 Q 128 157.8 132.5 154.5" fill="none" stroke="#35192e" strokeWidth="2.4" strokeLinecap="round" />
        <path
          d="M 128 50 C 88 50, 62 74, 60 116 C 59 139, 68 160, 84 171 C 77 156, 76 138, 82 119 C 85 109, 89 102, 93 96 C 91 106, 92 114, 96 119 C 100 113, 103 107, 106 101 C 108 110, 112 117, 118 122 C 122 114, 125 106, 127 99 C 130 109, 134 117, 140 121 C 144 114, 146 107, 148 100 C 152 108, 157 115, 163 121 C 167 114, 169 107, 170 100 C 175 114, 177 129, 176 144 C 175 155, 171 164, 165 172 C 183 162, 195 142, 195 116 C 193 74, 168 50, 128 50 Z"
          fill="url(#tsp-as-hairGrad)"
          stroke="#35192e"
          strokeWidth="4"
          strokeLinejoin="round"
        />
        <path d="M 96 111.5 Q 106 109.5 116 110.5" fill="none" stroke="#35192e" strokeWidth="1.8" strokeLinecap="round" opacity="0.6" />
        <path d="M 140 110.5 Q 150 109.5 160 111.5" fill="none" stroke="#35192e" strokeWidth="1.8" strokeLinecap="round" opacity="0.6" />
        <g fill="#ffffff" opacity="0.86">
          <ellipse cx="89" cy="84" rx="4.2" ry="9" transform="rotate(26 89 84)" />
          <ellipse cx="101" cy="76" rx="2.8" ry="5.5" transform="rotate(14 101 76)" />
          <ellipse cx="115" cy="74" rx="3.8" ry="7.2" transform="rotate(4 115 74)" />
          <ellipse cx="132" cy="74" rx="3" ry="6" transform="rotate(-7 132 74)" />
          <ellipse cx="147" cy="78" rx="3.4" ry="6.5" transform="rotate(-18 147 78)" />
        </g>
        <g transform="rotate(-28 159 95)">
          <rect x="145" y="90" width="28" height="10" rx="5" fill="url(#tsp-as-clipGrad)" stroke="#35192e" strokeWidth="3" />
          <line x1="150" y1="93.6" x2="167" y2="93.6" stroke="#ffffff" strokeWidth="1.8" strokeLinecap="round" opacity="0.9" />
        </g>
      </g>

      <circle cx="128" cy="128" r="82" fill="none" stroke="#35192e" strokeWidth="3.6" />
      <g strokeLinecap="round" strokeLinejoin="round">
        <path d="M 50 201 L 72 216 L 92 206 L 112 223 L 128 206 L 144 223 L 164 206 L 184 216 L 206 201" fill="none" stroke="#181026" strokeWidth="9.5" />
        <path d="M 50 201 L 72 216 L 92 206 L 112 223 L 128 206 L 144 223 L 164 206 L 184 216 L 206 201" fill="none" stroke="url(#tsp-as-pulseGrad)" strokeWidth="4.2" />
        <circle cx="128" cy="206" r="4.2" fill="#ff66b2" stroke="#181026" strokeWidth="2" />
        <circle cx="206" cy="201" r="4.2" fill="#34e8b4" stroke="#181026" strokeWidth="2" />
        <circle cx="50" cy="201" r="3.8" fill="#45d1ff" stroke="#181026" strokeWidth="2" />
      </g>
      <circle cx="128" cy="239" r="4.8" fill="none" stroke="#45d1ff" strokeWidth="2.5" />
      <circle cx="102" cy="235" r="3" fill="#ff66b2" />
      <circle cx="154" cy="235" r="3" fill="#b983ff" />
    </svg>
  )
}
