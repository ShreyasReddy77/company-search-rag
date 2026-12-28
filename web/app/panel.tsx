import { type ReactNode, useEffect, useRef } from "react";

/** What a small link opens over the page. The browser keeps the focus inside, closes it with Escape and gives the focus back. */
export function Panel({
  above,
  title,
  onClose,
  children,
}: {
  /** A few words over the title. */
  above?: string;
  title: string;
  /** Gets the value of the button that closed it, or nothing. The focus is back on the page by then. */
  onClose: (value: string) => void;
  children: ReactNode;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => dialog.current?.showModal(), []);

  return (
    <dialog
      ref={dialog}
      aria-labelledby="panel-title"
      onClose={(event) => onClose(event.currentTarget.returnValue)}
      onClick={(event) => event.target === dialog.current && dialog.current.close()}
    >
      <div className="panel">
        <header>
          <div>
            {above && <p className="above">{above}</p>}
            <h2 id="panel-title">{title}</h2>
          </div>
          <button type="button" className="link" onClick={() => dialog.current?.close()}>
            Close
          </button>
        </header>
        {children}
      </div>
    </dialog>
  );
}
