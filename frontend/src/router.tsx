import { useEffect, useState, type MouseEvent, type ReactNode } from 'react';

export function navigate(to: string): void {
  if (window.location.pathname === to) return;
  window.history.pushState(null, '', to);
  window.dispatchEvent(new PopStateEvent('popstate'));
  window.scrollTo(0, 0);
}

export function usePathname(): string {
  const [pathname, setPathname] = useState(() => window.location.pathname);
  useEffect(() => {
    const onChange = () => setPathname(window.location.pathname);
    window.addEventListener('popstate', onChange);
    return () => window.removeEventListener('popstate', onChange);
  }, []);
  return pathname;
}

export function caseIdFromPath(pathname: string): string | null {
  const match = /^\/cases\/([A-Za-z0-9.-]+)\/?$/.exec(pathname);
  return match?.[1] ?? null;
}

interface AppLinkProps {
  href: string;
  children: ReactNode;
  className?: string;
  ariaCurrent?: 'page';
}

export function AppLink({ href, children, className, ariaCurrent }: AppLinkProps) {
  function handleClick(event: MouseEvent<HTMLAnchorElement>) {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    navigate(href);
  }

  return (
    <a href={href} className={className} aria-current={ariaCurrent} onClick={handleClick}>
      {children}
    </a>
  );
}
