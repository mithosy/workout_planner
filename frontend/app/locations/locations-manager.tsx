"use client";

import { useEffect, useState } from "react";
import { AccessGate } from "@/components/access-gate";
import { EquipmentPicker } from "@/components/equipment-picker";
import {
  ApiError,
  createLocation,
  deleteLocation,
  getAuthStatus,
  listLocations,
  updateLocation,
  type AuthStatus,
  type Equipment,
  type Location,
} from "@/lib/api";

function describe(err: unknown): string {
  if (err instanceof ApiError) {
    return err.status === 401 ? "Sign in to save changes." : err.message;
  }
  return err instanceof Error ? err.message : "Something went wrong";
}

export function LocationsManager() {
  const [auth, setAuth] = useState<AuthStatus | null>(null);
  const [locations, setLocations] = useState<Location[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [newName, setNewName] = useState("");
  const [newEquipment, setNewEquipment] = useState<Equipment[]>([]);
  const [editing, setEditing] = useState<Location | null>(null);

  useEffect(() => {
    Promise.all([getAuthStatus(), listLocations()])
      .then(([a, l]) => {
        setAuth(a);
        setLocations(l);
      })
      .catch((err) => setError(describe(err)));
  }, []);

  const canWrite = auth?.authenticated ?? false;

  async function run(action: () => Promise<void>) {
    setError(null);
    try {
      await action();
      setLocations(await listLocations());
    } catch (err) {
      setError(describe(err));
    }
  }

  return (
    <>
      <section className="card">
        <h2>Access</h2>
        {auth ? (
          auth.gate_enabled ? (
            <AccessGate status={auth} onChange={setAuth} />
          ) : (
            <p className="muted">Write gate disabled (local development).</p>
          )
        ) : (
          <p className="muted">Checking…</p>
        )}
      </section>

      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}

      <section className="card" aria-labelledby="list-heading">
        <h2 id="list-heading">Your locations</h2>
        {locations === null ? (
          <p className="muted">Loading…</p>
        ) : locations.length === 0 ? (
          <p className="muted">No locations yet. Add one below.</p>
        ) : (
          <ul className="location-list">
            {locations.map((loc) =>
              editing?.id === loc.id ? (
                <li key={loc.id} className="location-edit">
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      run(async () => {
                        await updateLocation(loc.id, {
                          name: editing.name,
                          equipment: editing.equipment,
                        });
                        setEditing(null);
                      });
                    }}
                  >
                    <label htmlFor={`edit-name-${loc.id}`}>Name</label>
                    <input
                      id={`edit-name-${loc.id}`}
                      value={editing.name}
                      maxLength={80}
                      required
                      onChange={(e) => setEditing({ ...editing, name: e.target.value })}
                    />
                    <EquipmentPicker
                      idPrefix={`edit-${loc.id}`}
                      value={editing.equipment}
                      onChange={(equipment) => setEditing({ ...editing, equipment })}
                    />
                    <div className="row">
                      <button type="submit" className="btn" disabled={!canWrite}>
                        Save
                      </button>
                      <button type="button" className="btn btn-quiet" onClick={() => setEditing(null)}>
                        Cancel
                      </button>
                    </div>
                  </form>
                </li>
              ) : (
                <li key={loc.id}>
                  <div className="location-row">
                    <div>
                      <strong>{loc.name}</strong>
                      <div className="chips">
                        <span className="chip chip-fixed">bodyweight</span>
                        {loc.equipment.map((e) => (
                          <span key={e} className="chip chip-on">
                            {e}
                          </span>
                        ))}
                      </div>
                    </div>
                    <div className="row">
                      <button
                        type="button"
                        className="btn btn-quiet"
                        disabled={!canWrite}
                        onClick={() => setEditing({ ...loc })}
                      >
                        Edit
                      </button>
                      <button
                        type="button"
                        className="btn btn-quiet btn-danger"
                        disabled={!canWrite}
                        onClick={() => {
                          if (window.confirm(`Delete "${loc.name}"?`)) {
                            run(() => deleteLocation(loc.id));
                          }
                        }}
                      >
                        Delete
                      </button>
                    </div>
                  </div>
                </li>
              ),
            )}
          </ul>
        )}
      </section>

      <section className="card" aria-labelledby="add-heading">
        <h2 id="add-heading">Add a location</h2>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            run(async () => {
              await createLocation({ name: newName, equipment: newEquipment });
              setNewName("");
              setNewEquipment([]);
            });
          }}
        >
          <label htmlFor="new-name">Name</label>
          <input
            id="new-name"
            value={newName}
            placeholder="Home, Gym, Hotel…"
            maxLength={80}
            required
            onChange={(e) => setNewName(e.target.value)}
          />
          <EquipmentPicker idPrefix="new" value={newEquipment} onChange={setNewEquipment} />
          <button type="submit" className="btn" disabled={!canWrite || !newName.trim()}>
            Add location
          </button>
          {!canWrite && auth?.gate_enabled && (
            <p className="muted">Sign in above to add or change locations.</p>
          )}
        </form>
      </section>
    </>
  );
}
