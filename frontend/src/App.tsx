import { useEffect } from 'react';
import { AppHeader } from './components/AppHeader';
import { CasePage } from './pages/CasePage';
import { DashboardPage } from './pages/DashboardPage';
import { caseIdFromPath, usePathname } from './router';

export function App() {
  const pathname = usePathname();
  const caseId = caseIdFromPath(pathname);

  useEffect(() => {
    document.title = caseId
      ? `Případ ${caseId} | Komplikace mezi řádky`
      : 'Moje případy | Komplikace mezi řádky';
  }, [caseId]);

  if (caseId) {
    return <CasePage key={caseId} caseId={caseId} />;
  }

  return (
    <>
      <AppHeader />
      <DashboardPage />
    </>
  );
}
