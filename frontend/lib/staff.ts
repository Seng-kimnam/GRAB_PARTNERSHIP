import { api } from "@/lib/api";

// GET /me gives the user_id, name and role of the person who is signed in. true only for a demo without a backend.
const USE_SAMPLE_STAFF = false;

export type StaffRole = "admin" | "reviewer";
export type StaffIdentity = { user_id: string; name: string; role: StaffRole };

let cachedStaff: Promise<StaffIdentity> | undefined;

export function clearStaffCache() {
  cachedStaff = undefined;
}

export function loadStaff(): Promise<StaffIdentity> {
  if (USE_SAMPLE_STAFF) {
    return Promise.resolve({ user_id: "00000000-0000-0000-0000-000000000001", name: "Dara", role: "admin" });
  }
  if (!cachedStaff) {
    cachedStaff = api<StaffIdentity>("/me").catch((err) => {
      cachedStaff = undefined;
      throw err;
    });
  }
  return cachedStaff;
}
