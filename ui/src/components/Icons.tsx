import type { ReactNode, SVGProps } from "react";

export type IconName =
  | "plus"
  | "upload"
  | "folder"
  | "file"
  | "filePdf"
  | "fileDoc"
  | "fileSheet"
  | "image"
  | "check"
  | "close"
  | "chevronDown"
  | "chevronRight"
  | "download"
  | "restore"
  | "shield"
  | "lock"
  | "copy"
  | "eyeOff"
  | "scan"
  | "book"
  | "settings"
  | "loader"
  | "alert"
  | "checkCircle"
  | "arrowRight"
  | "info"
  | "refresh"
  | "key"
  | "tag"
  | "filter"
  | "layers"
  | "spark"
  | "menu"
  | "edit"
  | "clipboard"
  | "arrowUpRight"
  | "shieldOff"
  | "undo"
  | "redo";

const paths: Record<IconName, ReactNode> = {
  plus: <path d="M12 5v14M5 12h14" />,
  undo: (
    <>
      <path d="m9 7-5 5 5 5" />
      <path d="M4 12h9a6 6 0 0 1 6 6" />
    </>
  ),
  redo: (
    <>
      <path d="m15 7 5 5-5 5" />
      <path d="M20 12h-9a6 6 0 0 0-6 6" />
    </>
  ),
  upload: (
    <>
      <path d="M12 16V4" />
      <path d="m7 9 5-5 5 5" />
      <path d="M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3" />
    </>
  ),
  folder: (
    <path d="M3.5 7.5A1.5 1.5 0 0 1 5 6h4.2l2 2.2H19a1.5 1.5 0 0 1 1.5 1.5v7.8A1.5 1.5 0 0 1 19 19H5a1.5 1.5 0 0 1-1.5-1.5z" />
  ),
  file: (
    <>
      <path d="M6 3.5h7l5 5V20a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V4.5a1 1 0 0 1 1-1Z" />
      <path d="M13 3.5V9h5" />
    </>
  ),
  filePdf: (
    <>
      <path d="M6 3.5h7l5 5V20a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V4.5a1 1 0 0 1 1-1Z" />
      <path d="M13 3.5V9h5" />
      <path d="M8 16.5h1.7a1.35 1.35 0 0 0 0-2.7H8zm0 0v2m4-4.7v4.7h1.2a1.6 1.6 0 0 0 1.6-1.6v-1.5A1.6 1.6 0 0 0 13.2 14zm4-1.7h2.2" />
    </>
  ),
  fileDoc: (
    <>
      <path d="M6 3.5h7l5 5V20a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V4.5a1 1 0 0 1 1-1Z" />
      <path d="M13 3.5V9h5" />
      <path d="M8 14.5h8M8 17.5h8" />
    </>
  ),
  fileSheet: (
    <>
      <path d="M6 3.5h7l5 5V20a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V4.5a1 1 0 0 1 1-1Z" />
      <path d="M13 3.5V9h5" />
      <path d="M8 13h8v5H8zM8 15.5h8M11 13v5" />
    </>
  ),
  check: <path d="m5 12.5 4.3 4.3L19 7" />,
  close: <path d="m6 6 12 12M18 6 6 18" />,
  chevronDown: <path d="m6 9 6 6 6-6" />,
  chevronRight: <path d="m9 6 6 6-6 6" />,
  download: (
    <>
      <path d="M12 4v11" />
      <path d="m7.5 11 4.5 4.5 4.5-4.5" />
      <path d="M4.5 19.5h15" />
    </>
  ),
  restore: (
    <>
      <path d="M4 11a8 8 0 1 1 2.4 5.7" />
      <path d="M4 5v6h6" />
    </>
  ),
  shield: (
    <>
      <path d="M12 3 4.5 6v5.6c0 4.2 2.8 7.8 7.5 9.4 4.7-1.6 7.5-5.2 7.5-9.4V6z" />
      <path d="m8.5 12 2.4 2.4 4.6-4.8" />
    </>
  ),
  lock: (
    <>
      <rect x="4.5" y="10" width="15" height="10.5" rx="2" />
      <path d="M8 10V7.5a4 4 0 0 1 8 0V10M12 14v2.5" />
    </>
  ),
  copy: (
    <>
      <rect x="8.5" y="8.5" width="11" height="11.5" rx="2" />
      <path d="M15.5 8.5V6a1.5 1.5 0 0 0-1.5-1.5H6A1.5 1.5 0 0 0 4.5 6v8A1.5 1.5 0 0 0 6 15.5h2.5" />
    </>
  ),
  eyeOff: (
    <>
      <path d="M3 3l18 18" />
      <path d="M10.6 5.3A10 10 0 0 1 12 5c5.2 0 8.6 4.4 9.5 7-.4 1-1.2 2.4-2.4 3.8M6.6 6.7C4.5 8.1 3.1 10.3 2.5 12c.9 2.6 4.3 7 9.5 7 1.4 0 2.7-.3 3.8-.8" />
      <path d="M9.8 9.9a3 3 0 0 0 4.2 4.2" />
    </>
  ),
  scan: (
    <>
      <path d="M4 8V5.5A1.5 1.5 0 0 1 5.5 4H8M16 4h2.5A1.5 1.5 0 0 1 20 5.5V8M20 16v2.5a1.5 1.5 0 0 1-1.5 1.5H16M8 20H5.5A1.5 1.5 0 0 1 4 18.5V16" />
      <path d="M7.5 9h9M7.5 12h6M7.5 15h9" />
    </>
  ),
  book: (
    <>
      <path d="M4 5.5A1.5 1.5 0 0 1 5.5 4H11a2 2 0 0 1 2 2v14a2.2 2.2 0 0 0-2-1.2H4z" />
      <path d="M20 5.5A1.5 1.5 0 0 0 18.5 4H13a2 2 0 0 0-2 2v14a2.2 2.2 0 0 1 2-1.2h7z" />
    </>
  ),
  settings: (
    <>
      <circle cx="12" cy="12" r="3" />
      <path d="M19.2 13.3a7.7 7.7 0 0 0 0-2.6l2-1.5-2-3.4-2.3.9a8 8 0 0 0-2.2-1.3L14.3 3H9.7l-.4 2.4a8 8 0 0 0-2.2 1.3l-2.3-.9-2 3.4 2 1.5a7.7 7.7 0 0 0 0 2.6l-2 1.5 2 3.4 2.3-.9a8 8 0 0 0 2.2 1.3l.4 2.4h4.6l.4-2.4a8 8 0 0 0 2.2-1.3l2.3.9 2-3.4z" />
    </>
  ),
  loader: <path d="M12 3a9 9 0 1 0 9 9" />,
  alert: (
    <>
      <path d="M12 4 2.8 19.5h18.4z" />
      <path d="M12 9v4.5M12 16.5v.2" />
    </>
  ),
  checkCircle: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="m8 12 2.7 2.7L16 9.5" />
    </>
  ),
  arrowRight: <path d="M4 12h15M13 6l6 6-6 6" />,
  info: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 11v5M12 7.8v.2" />
    </>
  ),
  refresh: (
    <>
      <path d="M20 7v5h-5M4 17v-5h5" />
      <path d="M6.1 8.2A7 7 0 0 1 19.6 11M4.4 13A7 7 0 0 0 17.9 15.8" />
    </>
  ),
  key: (
    <>
      <circle cx="8" cy="15" r="4" />
      <path d="m11 12 9-9M16 7l2.5 2.5M13.5 9.5 16 12" />
    </>
  ),
  tag: (
    <>
      <path d="M3.5 11V5A1.5 1.5 0 0 1 5 3.5h6l9.5 9.5a1.5 1.5 0 0 1 0 2.1l-5.4 5.4a1.5 1.5 0 0 1-2.1 0z" />
      <circle cx="8" cy="8" r="1.3" />
    </>
  ),
  filter: <path d="M4 5h16l-6 7.5V19l-4 1.5v-8z" />,
  layers: (
    <>
      <path d="m12 3 9 5-9 5-9-5z" />
      <path d="m3 12 9 5 9-5M3 16l9 5 9-5" />
    </>
  ),
  spark: (
    <>
      <path d="m12 3 1.9 5.7L19.5 11l-5.6 2.2L12 19l-1.9-5.8L4.5 11l5.6-2.3z" />
      <path d="M19 17v4M17 19h4" />
    </>
  ),
  menu: <path d="M4 7h16M4 12h16M4 17h16" />,
  edit: (
    <>
      <path d="M4 20h4l11-11a2.8 2.8 0 0 0-4-4L4 16z" />
      <path d="m13.5 6.5 4 4" />
    </>
  ),
  clipboard: (
    <>
      <rect x="5" y="5" width="14" height="16" rx="2" />
      <path d="M9 5V3.5h6V5M9 10h6M9 14h6M9 17.5h3.5" />
    </>
  ),
  arrowUpRight: <path d="M7 17 17 7M8 7h9v9" />,
  shieldOff: (
    <>
      <path d="M12 3 4.5 6v5.6c0 4.2 2.8 7.8 7.5 9.4 4.7-1.6 7.5-5.2 7.5-9.4V6z" />
      <path d="m9 9 6 6M15 9l-6 6" />
    </>
  ),
  image: (
    <>
      <rect x="3" y="4" width="18" height="16" rx="2.5" />
      <circle cx="8.5" cy="9" r="1.5" />
      <path d="m4 17 5-5 4 4 2.5-2.5L20 18" />
    </>
  ),
};

interface IconProps extends Omit<SVGProps<SVGSVGElement>, "name"> {
  name: IconName;
  size?: number;
}

export function Icon({ name, size = 18, className, ...rest }: IconProps) {
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
      className={className}
      {...rest}
    >
      {paths[name]}
    </svg>
  );
}
