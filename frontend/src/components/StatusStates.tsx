import { GovButton, GovLoading } from '@gov-design-system-ce/react';

export function LoadingState({ caseId }: { caseId: string }) {
  return (
    <section className="kmr-status-card" role="status" aria-live="polite">
      <GovLoading size="m" />
      <h1 className="kmr-status-title">Načítání případu {caseId}</h1>
      <div className="kmr-status-sub">
        Načítáme klinické dokumenty a hodnocení kvality ze serveru FHIR.
      </div>
    </section>
  );
}

export function ErrorState({
  caseId,
  message,
  onRetry,
}: {
  caseId: string;
  message: string;
  onRetry: () => void;
}) {
  return (
    <section className="kmr-status-card" role="alert">
      <h1 className="kmr-status-title">Nepodařilo se načíst případ {caseId}</h1>
      <div className="kmr-status-sub">{message}</div>
      <div className="kmr-status-actions">
        <GovButton
          type="solid"
          color="primary"
          size="m"
          nativeType="button"
          className="kmr-btn"
          onClick={onRetry}
        >
          Zkusit znovu
        </GovButton>
      </div>
    </section>
  );
}

export function EmptyCaseState({
  caseId,
  onRetry,
}: {
  caseId: string;
  onRetry: () => void;
}) {
  return (
    <section className="kmr-status-card">
      <h1 className="kmr-status-title">Případ {caseId} neobsahuje žádné zprávy</h1>
      <div className="kmr-status-sub">
        V úložišti FHIR nebyly pro tento případ nalezeny žádné klinické dokumenty ani nálezy.
      </div>
      <div className="kmr-status-actions">
        <GovButton
          type="outlined"
          color="primary"
          size="m"
          nativeType="button"
          className="kmr-btn"
          onClick={onRetry}
        >
          Obnovit
        </GovButton>
      </div>
    </section>
  );
}
