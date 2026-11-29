export function AppHeader() {
  return (
    <header className="app-header">
      <div className="app-header__inner">
        <div className="app-brand">
          <span>Komplikace mezi řádky</span>
          <span className="app-brand__sub">Kontrola pooperačních komplikací</span>
        </div>
        <div className="app-user">
          <strong>MUDr. Jan Novák</strong>
        </div>
      </div>
    </header>
  );
}
