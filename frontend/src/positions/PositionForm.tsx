import { useState, type FormEvent } from "react";
import { ApiError } from "../api/client";
import type { Position, PositionInput } from "../api/positions";

// Keys are the API's error locations without the leading "body", joined by dots.
const FIELDS = [
  "title",
  "jd_text",
  "values_profile",
  "scoring_config.weights.hard",
  "scoring_config.weights.soft",
  "scoring_config.weights.cultural",
  "scoring_config.hard_floor",
  "scoring_config.threshold",
];
const FALLBACK = "Could not save the position. Try again.";

interface FormErrors {
  fields: Record<string, string>;
  general: string[];
}

interface ValidationItem {
  loc: (string | number)[];
  msg: string;
}

interface Values {
  title: string;
  jd_text: string;
  values_profile: string;
  hard: string;
  soft: string;
  cultural: string;
  hard_floor: string;
  threshold: string;
}

const DEFAULTS: Values = {
  title: "",
  jd_text: "",
  values_profile: "",
  hard: "0.5",
  soft: "0.2",
  cultural: "0.3",
  hard_floor: "50",
  threshold: "65",
};

function toValues(position?: Position): Values {
  if (!position) return DEFAULTS;
  const { weights, hard_floor, threshold } = position.scoring_config;
  return {
    title: position.title,
    jd_text: position.jd_text,
    values_profile: position.values_profile,
    hard: String(weights.hard),
    soft: String(weights.soft),
    cultural: String(weights.cultural),
    hard_floor: String(hard_floor),
    threshold: String(threshold),
  };
}

// A blank number becomes NaN, which JSON serializes as null, so the API rejects it next to its field
// instead of the form silently sending 0.
const num = (text: string): number => (text.trim() === "" ? NaN : Number(text));

function toBody(v: Values): PositionInput {
  return {
    title: v.title,
    jd_text: v.jd_text,
    values_profile: v.values_profile,
    scoring_config: {
      weights: { hard: num(v.hard), soft: num(v.soft), cultural: num(v.cultural) },
      hard_floor: num(v.hard_floor),
      threshold: num(v.threshold),
    },
  };
}

function toErrors(detail: unknown): FormErrors {
  const errors: FormErrors = { fields: {}, general: [] };
  if (typeof detail === "string") errors.general.push(detail);
  if (Array.isArray(detail)) {
    for (const item of detail as ValidationItem[]) {
      const name = item.loc.slice(1).join(".");
      if (FIELDS.includes(name)) errors.fields[name] = item.msg;
      else errors.general.push(item.msg);
    }
  }
  if (!Object.keys(errors.fields).length && !errors.general.length) errors.general.push(FALLBACK);
  return errors;
}

const errorId = (name: string) => `error-${name.replace(/\./g, "-")}`;

interface InputProps {
  name: string;
  label: string;
  value: string;
  onChange: (value: string) => void;
  errors: FormErrors["fields"];
  type?: "text" | "number";
  step?: string;
  multiline?: boolean;
}

function FieldInput({ name, label, value, onChange, errors, type = "text", step, multiline }: InputProps) {
  const message = errors[name];
  const control = {
    id: name,
    value,
    onChange: (event: { target: { value: string } }) => onChange(event.target.value),
    "aria-invalid": message ? true : undefined,
    "aria-describedby": message ? errorId(name) : undefined,
  };
  return (
    <div>
      <label>
        {label}
        {multiline ? (
          <textarea {...control} />
        ) : (
          <input {...control} type={type} step={step} />
        )}
      </label>
      {message && <span id={errorId(name)}>{message}</span>}
    </div>
  );
}

export interface PositionFormProps {
  initial?: Position;
  onSubmit: (body: PositionInput) => Promise<void>;
}

export function PositionForm({ initial, onSubmit }: PositionFormProps) {
  const [values, setValues] = useState<Values>(() => toValues(initial));
  const [errors, setErrors] = useState<FormErrors>({ fields: {}, general: [] });
  const [saving, setSaving] = useState(false);

  const set = (key: keyof Values) => (value: string) => setValues((v) => ({ ...v, [key]: value }));

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setErrors({ fields: {}, general: [] });
    setSaving(true);
    try {
      await onSubmit(toBody(values));
    } catch (error) {
      setErrors(toErrors(error instanceof ApiError ? error.detail : undefined));
      setSaving(false);
    }
  }

  const fieldProps = { errors: errors.fields };
  return (
    <form onSubmit={handleSubmit} noValidate>
      {errors.general.map((message) => (
        <p role="alert" key={message}>
          {message}
        </p>
      ))}
      <FieldInput name="title" label="Title" value={values.title} onChange={set("title")} {...fieldProps} />
      <FieldInput
        name="jd_text"
        label="Job description"
        value={values.jd_text}
        onChange={set("jd_text")}
        multiline
        {...fieldProps}
      />
      <FieldInput
        name="values_profile"
        label="Values profile"
        value={values.values_profile}
        onChange={set("values_profile")}
        multiline
        {...fieldProps}
      />
      <fieldset>
        <legend>Scoring</legend>
        <FieldInput name="scoring_config.weights.hard" label="Hard weight" type="number" step="0.1" value={values.hard} onChange={set("hard")} {...fieldProps} />
        <FieldInput name="scoring_config.weights.soft" label="Soft weight" type="number" step="0.1" value={values.soft} onChange={set("soft")} {...fieldProps} />
        <FieldInput name="scoring_config.weights.cultural" label="Cultural weight" type="number" step="0.1" value={values.cultural} onChange={set("cultural")} {...fieldProps} />
        <FieldInput name="scoring_config.hard_floor" label="Hard floor" type="number" value={values.hard_floor} onChange={set("hard_floor")} {...fieldProps} />
        <FieldInput name="scoring_config.threshold" label="Threshold" type="number" value={values.threshold} onChange={set("threshold")} {...fieldProps} />
      </fieldset>
      <button type="submit" disabled={saving}>
        Save
      </button>
    </form>
  );
}
