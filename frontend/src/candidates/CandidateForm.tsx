import { useState, type FormEvent } from "react";
import { Link } from "react-router";
import { ApiError } from "../api/client";
import { updateCandidate, type Candidate } from "../api/candidates";

interface Props {
  candidate: Candidate;
  onSaved: (candidate: Candidate) => void;
  onCancel: () => void;
}

export function CandidateForm({ candidate, onSaved, onCancel }: Props) {
  const [values, setValues] = useState({
    full_name: candidate.full_name,
    email: candidate.email ?? "",
    phone: candidate.phone,
    linkedin_url: candidate.linkedin_url ?? "",
  });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const field = (name: keyof typeof values, label: string) => (
    <label>
      {label}
      <input value={values[name]} onChange={(e) => setValues({ ...values, [name]: e.target.value })} />
    </label>
  );

  async function submit(e: FormEvent) {
    e.preventDefault();
    setSaving(true);
    setError(null);
    try {
      onSaved(await updateCandidate(candidate.id, values));
    } catch (err) {
      setError(err);
      setSaving(false);
    }
  }

  const duplicateId =
    error instanceof ApiError && error.status === 409
      ? (error.detail as { candidate_id: number }).candidate_id
      : null;

  return (
    <form onSubmit={submit}>
      {field("full_name", "Name")}
      {field("email", "Email")}
      {field("phone", "Phone")}
      {field("linkedin_url", "LinkedIn")}
      {error !== null && (
        <p role="alert">
          {duplicateId === null ? (
            "Could not save the candidate. Try again."
          ) : (
            <>
              Another candidate already has this email or LinkedIn.{" "}
              <Link to={`/candidates/${duplicateId}`}>View candidate</Link>
            </>
          )}
        </p>
      )}
      <button type="submit" disabled={saving}>
        Save
      </button>
      <button type="button" onClick={onCancel}>
        Cancel
      </button>
    </form>
  );
}
