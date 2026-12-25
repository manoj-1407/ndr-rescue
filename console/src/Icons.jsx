import React from "react";

const base = (size) => ({
  width: size,
  height: size,
  viewBox: "0 0 24 24",
  fill: "none",
  stroke: "currentColor",
  strokeWidth: 1.85,
  strokeLinecap: "round",
  strokeLinejoin: "round",
  "aria-hidden": true,
});

export const IconBrand = ({ size = 24 }) => (
  <svg width={size} height={size} viewBox="0 0 64 64" fill="none" aria-hidden="true">
    <rect width="64" height="64" rx="15" fill="var(--brand)" />
    <path d="M18 39L32 17L46 39L32 33L18 39Z" fill="#FFFFFF" />
    <circle cx="32" cy="45" r="4" fill="#F97316" />
  </svg>
);

export const IconHome = ({ size = 17 }) => (
  <svg {...base(size)}><path d="M3 10.5L12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1z" /></svg>
);
export const IconInbox = ({ size = 17 }) => (
  <svg {...base(size)}><path d="M22 12h-6l-2 3h-4l-2-3H2" /><path d="M5.45 5.11L2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z" /></svg>
);
export const IconChat = ({ size = 17 }) => (
  <svg {...base(size)}><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" /></svg>
);
export const IconDatabase = ({ size = 17 }) => (
  <svg {...base(size)}><ellipse cx="12" cy="5" rx="9" ry="3" /><path d="M21 12c0 1.66-4 3-9 3s-9-1.34-9-3" /><path d="M3 5v14c0 1.66 4 3 9 3s9-1.34 9-3V5" /></svg>
);
export const IconChart = ({ size = 17 }) => (
  <svg {...base(size)}><path d="M3 3v18h18" /><path d="M7 16v-4" /><path d="M12 16V8" /><path d="M17 16v-6" /></svg>
);
export const IconFlask = ({ size = 17 }) => (
  <svg {...base(size)}><path d="M9 3h6" /><path d="M10 3v6l-5 9a2 2 0 0 0 1.73 3h10.54A2 2 0 0 0 19 18l-5-9V3" /><path d="M7 14h10" /></svg>
);
export const IconShield = ({ size = 17 }) => (
  <svg {...base(size)}><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" /><path d="m9 12 2 2 4-4" /></svg>
);
export const IconLayers = ({ size = 17 }) => (
  <svg {...base(size)}><polygon points="12 2 2 7 12 12 22 7 12 2" /><polyline points="2 17 12 22 22 17" /><polyline points="2 12 12 17 22 12" /></svg>
);
export const IconCode = ({ size = 17 }) => (
  <svg {...base(size)}><polyline points="16 18 22 12 16 6" /><polyline points="8 6 2 12 8 18" /></svg>
);
export const IconBook = ({ size = 17 }) => (
  <svg {...base(size)}><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20" /><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z" /></svg>
);
export const IconGlobe = ({ size = 17 }) => (
  <svg {...base(size)}><circle cx="12" cy="12" r="10" /><path d="M2 12h20" /><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z" /></svg>
);
export const IconSearch = ({ size = 15 }) => (
  <svg {...base(size)}><circle cx="11" cy="11" r="8" /><line x1="21" y1="21" x2="16.65" y2="16.65" /></svg>
);
export const IconSun = ({ size = 16 }) => (
  <svg {...base(size)}><circle cx="12" cy="12" r="4" /><path d="M12 2v2m0 16v2M4.93 4.93l1.41 1.41m11.32 11.32 1.41 1.41M2 12h2m16 0h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41" /></svg>
);
export const IconMoon = ({ size = 16 }) => (
  <svg {...base(size)}><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z" /></svg>
);
export const IconMenu = ({ size = 18 }) => (
  <svg {...base(size)}><line x1="3" y1="6" x2="21" y2="6" /><line x1="3" y1="12" x2="21" y2="12" /><line x1="3" y1="18" x2="21" y2="18" /></svg>
);
export const IconX = ({ size = 18 }) => (
  <svg {...base(size)}><line x1="18" y1="6" x2="6" y2="18" /><line x1="6" y1="6" x2="18" y2="18" /></svg>
);
export const IconArrowRight = ({ size = 15 }) => (
  <svg {...base(size)}><line x1="5" y1="12" x2="19" y2="12" /><polyline points="12 5 19 12 12 19" /></svg>
);
export const IconChevronRight = ({ size = 14 }) => (
  <svg {...base(size)}><polyline points="9 18 15 12 9 6" /></svg>
);
export const IconSidebar = ({ size = 17 }) => (
  <svg {...base(size)}><rect x="3" y="3" width="18" height="18" rx="2" /><line x1="9" y1="3" x2="9" y2="21" /></svg>
);
export const IconCheck = ({ size = 15 }) => (
  <svg {...base(size)}><polyline points="20 6 9 17 4 12" /></svg>
);
export const IconCopy = ({ size = 14 }) => (
  <svg {...base(size)}><rect x="9" y="9" width="13" height="13" rx="2" /><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" /></svg>
);
export const IconRefresh = ({ size = 14 }) => (
  <svg {...base(size)}><polyline points="23 4 23 10 17 10" /><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10" /></svg>
);
export const IconDownload = ({ size = 14 }) => (
  <svg {...base(size)}><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" /><polyline points="7 10 12 15 17 10" /><line x1="12" y1="15" x2="12" y2="3" /></svg>
);
export const IconLogOut = ({ size = 15 }) => (
  <svg {...base(size)}><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" /><polyline points="16 17 21 12 16 7" /><line x1="21" y1="12" x2="9" y2="12" /></svg>
);
export const IconLock = ({ size = 15 }) => (
  <svg {...base(size)}><rect x="3" y="11" width="18" height="11" rx="2" /><path d="M7 11V7a5 5 0 0 1 10 0v4" /></svg>
);
export const IconAlert = ({ size = 15 }) => (
  <svg {...base(size)}><path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z" /><line x1="12" y1="9" x2="12" y2="13" /><line x1="12" y1="17" x2="12.01" y2="17" /></svg>
);
export const IconSend = ({ size = 15 }) => (
  <svg {...base(size)}><line x1="22" y1="2" x2="11" y2="13" /><polygon points="22 2 15 22 11 13 2 9 22 2" /></svg>
);
export const IconZap = ({ size = 15 }) => (
  <svg {...base(size)}><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2" /></svg>
);
