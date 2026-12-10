import { useEffect, useState } from "react";
import { Link } from "react-router";
import { listPositions, type Position } from "../api/positions";

export function PositionsPage() {
  const [positions, setPositions] = useState<Position[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    listPositions().then(setPositions, () => setError("Could not load positions"));
  }, []);

  return (
    <>
      <h1>Positions</h1>
      <p>
        <Link to="/positions/new">New position</Link>
      </p>
      {error && <p role="alert">{error}</p>}
      {positions?.length === 0 && <p>No positions yet</p>}
      {positions && positions.length > 0 && (
        <table>
          <thead>
            <tr>
              <th className="rail" />
              <th>Title</th>
              <th>Status</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {positions.map((p) => (
              <tr key={p.id} className={p.status === "closed" ? "is-closed" : "is-open"}>
                <td className="rail" aria-hidden="true" />
                <td><Link to={`/positions/${p.id}`}>{p.title}</Link></td>
                <td>
                  <span className={`badge badge-${p.status}`}>{p.status}</span>
                </td>
                <td>
                  <Link to={`/positions/${p.id}/edit`}>Edit</Link> <Link to={`/positions/${p.id}/pipeline`}>Pipeline</Link>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}
