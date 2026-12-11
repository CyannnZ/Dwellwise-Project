export function Icon({name, size = 20}: {name: string; size?: number}) {
  const paths: Record<string, React.ReactNode> = {
    walk:<><circle cx="14" cy="3.5" r="1.5"/><path d="m6 12 1.5-3 4.5-2 3 4.5 4 1.5m-7-6-2 7 4.5 3 1 5M10 14l-2.5 5L4 21"/></>,
    transit:<><rect x="4" y="2" width="16" height="17" rx="4"/><path d="M4 12h16M4 6h16M9 19l-3 3m9-3 3 3M8 15.5h.5m7 0h.5"/></>,
    drive:<path d="M4 11l2.1-5.3A2 2 0 0 1 8 4.5h8a2 2 0 0 1 1.9 1.2L20 11M4 11h16l1.5 2.6V19h-19v-5.4L4 11ZM5 19v2m14-2v2M6 15h2m8 0h2M4 10l-2-1m18 1 2-1"/>,
    pencil:<path d="M15 5l4 4M4 20l4.5-1L20 7.5a2.83 2.83 0 0 0-4-4L5 15.5 4 20Z"/>,
    trash:<><path d="M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7"/></>,
    clipboard:<><rect x="5" y="4" width="14" height="17" rx="2"/><rect x="9" y="2" width="6" height="4" rx="1" fill="currentColor"/></>,
    square:<rect x="1.2" y="1.2" width="21.6" height="21.6" rx="4" fill="currentColor" stroke="none"/>,
    heart:<path d="M20.8 4.6a5.5 5.5 0 0 0-7.8 0L12 5.7l-1.1-1.1a5.5 5.5 0 0 0-7.8 7.8L12 21l8.8-8.6a5.5 5.5 0 0 0 0-7.8Z"/>,
    'chevron-down':<path d="m6 9 6 6 6-6"/>,
    'arrow-up':<path d="M12 20V4m-7 7 7-7 7 7"/>,
    'corner-right':<path d="M5 4v10h15m-6-6 6 6-6 6"/>,
    home:<><path d="m3 10 9-7 9 7v10a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1Z"/><path d="M9 21v-8h6v8"/></>,
    chart:<><path d="M4 4v16h17M8 15v-4m5 4V7m5 8v-6"/></>,
    sliders:<><path d="M4 7h7m4 0h5M4 17h3m4 0h9"/><circle cx="13" cy="7" r="2"/><circle cx="9" cy="17" r="2"/></>,
    layers:<><path d="m3 7 9-4 9 4-9 4Zm0 5 9 4 9-4M3 17l9 4 9-4"/></>,
    pin:<><path d="M20 10c0 6-8 11-8 11S4 16 4 10a8 8 0 0 1 16 0Z"/><circle cx="12" cy="10" r="2.5"/></>,
    check:<path d="m5 12 4 4L19 6"/>, plus:<path d="M12 5v14M5 12h14"/>,
    close:<path d="m6 6 12 12M6 18 18 6"/>, info:<><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7v1"/></>,
    refresh:<><path d="M20 7v5h-5M4 17v-5h5"/><path d="M6 7a7 7 0 0 1 12-1l2 6M4 12l2 6a7 7 0 0 0 12-1"/></>,
    link:<><path d="M14 3h7v7M21 3l-9 9"/><path d="M10 5H5a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-5"/></>,
  };
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{paths[name] ?? paths.info}</svg>;
}
