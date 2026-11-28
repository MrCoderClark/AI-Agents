const PATHS = {
  workflow: (
    <>
      <rect x="2" y="3" width="5" height="4" rx="1" />
      <rect x="13" y="3" width="5" height="4" rx="1" />
      <rect x="13" y="13" width="5" height="4" rx="1" />
      <path d="M7 5h6M15.5 7v6M7 5c3 0 3 10 6 10" />
    </>
  ),
  layers: (
    <>
      <path d="M10 2.5 17.5 6.5 10 10.5 2.5 6.5Z" />
      <path d="M2.5 10 10 14l7.5-4M2.5 13.5 10 17.5l7.5-4" />
    </>
  ),
  file: (
    <>
      <path d="M5 2.5h6.5L15 6v11.5H5Z" />
      <path d="M11.5 2.5V6H15M7.5 10h5M7.5 13h5" />
    </>
  ),
  code: <path d="M7 6 3 10l4 4M13 6l4 4-4 4M11 4.5 9 15.5" />,
  flask: <path d="M8 2.5h4M8.5 2.5v5L4 16a1 1 0 0 0 .9 1.5h10.2A1 1 0 0 0 16 16l-4.5-8.5v-5M6 12.5h8" />,
  settings: (
    <>
      <circle cx="10" cy="10" r="2.5" />
      <path d="M10 2.5v2M10 15.5v2M2.5 10h2M15.5 10h2M4.7 4.7l1.4 1.4M13.9 13.9l1.4 1.4M4.7 15.3l1.4-1.4M13.9 6.1l1.4-1.4" />
    </>
  ),
  wrench: (
    <path d="M12.5 3a4 4 0 0 0-4.3 5.3L3 13.5 6.5 17l5.2-5.2A4 4 0 0 0 17 7.5l-2.5 2.5-2.5-.5-.5-2.5Z" />
  ),
  split: <path d="M10 17.5V11L5 6M10 11l5-5M3 3.5h4v4M17 3.5h-4v4" />,
  loop: (
    <>
      <path d="M15 8a5 5 0 0 0-9.3-1.5M5 12a5 5 0 0 0 9.3 1.5" />
      <path d="M5.5 3v3.5H9M14.5 17v-3.5H11" />
    </>
  ),
  database: (
    <>
      <ellipse cx="10" cy="5" rx="6" ry="2.5" />
      <path d="M4 5v10c0 1.4 2.7 2.5 6 2.5s6-1.1 6-2.5V5M4 10c0 1.4 2.7 2.5 6 2.5s6-1.1 6-2.5" />
    </>
  ),
  output: <path d="M8 3.5H4.5v13H8M12 6.5 15.5 10 12 13.5M15.5 10H8" />,
  branch: (
    <>
      <circle cx="6" cy="4.5" r="2" />
      <circle cx="6" cy="15.5" r="2" />
      <circle cx="14" cy="6.5" r="2" />
      <path d="M6 6.5v7M14 8.5c0 3-8 2-8 5" />
    </>
  ),
  chevronDown: <path d="M6 8l4 4 4-4" />,
  chevronLeft: <path d="M12 5 7 10l5 5" />,
  chevronRight: <path d="M8 5l5 5-5 5" />,
  play: <path d="M6.5 4.5v11l9-5.5Z" />,
  trash: <path d="M3.5 5.5h13M8 5.5V3.5h4v2M5.5 5.5l.8 11h7.4l.8-11M8.5 8.5v5M11.5 8.5v5" />,
} as const;

export type IconName = keyof typeof PATHS;

type IconProps = {
  name: IconName;
  className?: string;
};

export function Icon({ name, className = "size-4" }: IconProps) {
  return (
    <svg
      viewBox="0 0 20 20"
      width="16"
      height="16"
      className={`shrink-0 ${className}`}
      fill="none"
      stroke="currentColor"
      strokeWidth={1.5}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {PATHS[name]}
    </svg>
  );
}
