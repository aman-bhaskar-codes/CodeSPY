import { api, mutationHeaders, request } from "../../api/client";
import {
  PreferencesConflict,
  type Kind,
  type PreferencesApi,
  type Stored,
} from "./sync";

interface Preference {
  content: string;
  revision: number;
}

/** The `/me/settings` and `/me/keybindings` routes. */
export function realPreferencesApi(): PreferencesApi {
  return {
    async load(kind: Kind): Promise<Stored> {
      return request<Preference>(`/me/${kind}`);
    },
    async save(kind, content, base) {
      const csrf = (await api.session()).csrf_token;
      const response = await fetch(`/api/v1/me/${kind}`, {
        method: "PUT",
        credentials: "same-origin",
        redirect: "error",
        headers: mutationHeaders(csrf),
        body: JSON.stringify({ content, base_revision: base }),
      });
      if (response.status === 409) {
        const body = (await response.json()) as Preference;
        throw new PreferencesConflict({
          content: body.content,
          revision: body.revision,
        });
      }
      if (!response.ok)
        throw new Error(`preferences save failed (${response.status})`);
      return (await response.json()) as Stored;
    },
  };
}
