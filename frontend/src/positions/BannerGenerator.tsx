import { useEffect, useRef, useState, type FormEvent, type ReactNode, type RefObject } from "react";
import { ApiError } from "../api/client";
import { generateBanner, type Position } from "../api/positions";

interface Props {
  position: Position;
  onClose: () => void;
}

function useDialog(ref: RefObject<HTMLDialogElement | null>) {
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof el.showModal !== "function") return;
    try {
      if (el.open) el.close();
      el.showModal();
    } catch {
      el.setAttribute("open", "");
    }
    return () => {
      if (el.open) el.close();
    };
  }, [ref]);
}

function Modal({
  title,
  onClose,
  className,
  children,
}: {
  title: string;
  onClose: () => void;
  className?: string;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = title.toLowerCase().replace(/\s+/g, "-");
  useDialog(ref);

  return (
    <dialog
      ref={ref}
      open
      className={className ? `modal ${className}` : "modal"}
      role="dialog"
      aria-modal="true"
      aria-labelledby={titleId}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <h2 id={titleId}>{title}</h2>
      {children}
    </dialog>
  );
}

export function BannerGenerator({ position, onClose }: Props) {
  const [jdText, setJdText] = useState(position.jd_text);
  const [style, setStyle] = useState("");
  const [notes, setNotes] = useState("");
  const [references, setReferences] = useState<File[]>([]);
  const [images, setImages] = useState<File[]>([]);
  const [loading, setLoading] = useState(false);
  const [blobUrl, setBlobUrl] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Revoke the object URL when it changes (old URL revoked before new one is set) or on unmount.
  useEffect(() => {
    if (!blobUrl) return;
    return () => {
      URL.revokeObjectURL(blobUrl);
    };
  }, [blobUrl]);

  async function handleGenerate(event: FormEvent) {
    event.preventDefault();
    setLoading(true);
    setError(null);
    setBlobUrl(null); // triggers revocation of the previous URL via effect cleanup
    try {
      const blob = await generateBanner(position.id, { jdText, style, notes, references, images });
      setBlobUrl(URL.createObjectURL(blob));
    } catch (err) {
      const detail =
        err instanceof ApiError && typeof err.detail === "string"
          ? err.detail
          : "Banner generation failed";
      setError(detail);
    } finally {
      setLoading(false);
    }
  }

  return (
    <>
      <Modal title="Banner" onClose={onClose}>
        <form data-testid="banner-generator" onSubmit={handleGenerate}>
          <div>
            <label htmlFor="bg-jd">Job description</label>
            <textarea id="bg-jd" value={jdText} onChange={(e) => setJdText(e.target.value)} />
          </div>
          <div>
            <label htmlFor="bg-style">Style instructions</label>
            <textarea id="bg-style" value={style} onChange={(e) => setStyle(e.target.value)} />
          </div>
          <div>
            <label htmlFor="bg-notes">Notes / things to keep in mind</label>
            <textarea id="bg-notes" value={notes} onChange={(e) => setNotes(e.target.value)} />
          </div>
          <div>
            <label htmlFor="bg-references">Style references</label>
            <input
              id="bg-references"
              type="file"
              accept="image/*"
              multiple
              onChange={(e) => setReferences(Array.from(e.target.files ?? []))}
            />
          </div>
          <div>
            <label htmlFor="bg-images">Images that must appear</label>
            <input
              id="bg-images"
              type="file"
              accept="image/*"
              multiple
              onChange={(e) => setImages(Array.from(e.target.files ?? []))}
            />
          </div>
          {error && <p role="alert">{error}</p>}
          <div className="modal-actions">
            <button type="submit" disabled={loading}>
              Generate
            </button>
            <button type="button" onClick={onClose}>
              Close
            </button>
          </div>
        </form>
      </Modal>
      {blobUrl && (
        <Modal title="Banner preview" onClose={() => setBlobUrl(null)} className="modal-preview">
          <img src={blobUrl} alt="Banner preview" />
          <div className="modal-actions">
            <a href={blobUrl} download={`banner-position-${position.id}.png`}>
              Download banner
            </a>
            <button type="button" onClick={() => setBlobUrl(null)}>
              Close
            </button>
          </div>
        </Modal>
      )}
    </>
  );
}
