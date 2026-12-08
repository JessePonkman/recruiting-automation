import { useEffect, useState } from "react";
import { ApiError } from "../api/client";
import { generateBanner, type Position } from "../api/positions";

interface Props {
  position: Position;
}

export function BannerGenerator({ position }: Props) {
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

  async function handleGenerate() {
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
    <div data-testid="banner-generator">
      <div>
        <label htmlFor="bg-jd">Job description</label>
        <textarea
          id="bg-jd"
          value={jdText}
          onChange={(e) => setJdText(e.target.value)}
        />
      </div>
      <div>
        <label htmlFor="bg-style">Style instructions</label>
        <textarea
          id="bg-style"
          value={style}
          onChange={(e) => setStyle(e.target.value)}
        />
      </div>
      <div>
        <label htmlFor="bg-notes">Notes / things to keep in mind</label>
        <textarea
          id="bg-notes"
          value={notes}
          onChange={(e) => setNotes(e.target.value)}
        />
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
      <button type="button" onClick={handleGenerate} disabled={loading}>
        Generate
      </button>
      {error && <p role="alert">{error}</p>}
      {blobUrl && (
        <>
          <img src={blobUrl} alt="Banner preview" />
          <a href={blobUrl} download={`banner-position-${position.id}.png`}>
            Download banner
          </a>
        </>
      )}
    </div>
  );
}
