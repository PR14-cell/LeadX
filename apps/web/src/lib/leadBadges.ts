export interface PhoneBadgeMeta {
  label: string;
  toneClass: string;
}

export function getPhoneBadgeMeta(phoneType?: string | null): PhoneBadgeMeta | null {
  switch (phoneType) {
    case "verified_direct":
      return {
        label: "Verified direct",
        toneClass: "bg-emerald-50 border border-emerald-200 text-emerald-700",
      };
    case "likely_direct":
    case "direct_local":
      return {
        label: "Likely direct",
        toneClass: "bg-teal-50 border border-teal-200 text-teal-700",
      };
    case "main_reception":
      return {
        label: "Reception",
        toneClass: "bg-zinc-100 border border-zinc-200 text-zinc-600",
      };
    case "shared_reception":
      return {
        label: "Shared line",
        toneClass: "bg-amber-50 border border-amber-200 text-amber-800",
      };
    case "centralized_scheduling":
      return {
        label: "Central sched",
        toneClass: "bg-amber-50 border border-amber-200 text-amber-800",
      };
    case "likely_ivr":
      return {
        label: "IVR",
        toneClass: "bg-amber-50 border border-amber-200 text-amber-700",
      };
    case "toll_free":
      return {
        label: "Toll-free",
        toneClass: "bg-amber-50 border border-amber-200 text-amber-700",
      };
    case "fax":
      return {
        label: "Fax",
        toneClass: "bg-zinc-100 border border-zinc-200 text-zinc-600",
      };
    default:
      return null;
  }
}

export function formatOwnershipLabel(ownership?: string | null): string | null {
  switch (ownership) {
    case "solo_independent":
      return "Solo independent";
    case "small_group_independent":
      return "Independent group";
    case "independent_specialty":
      return "Independent specialty";
    case "corporate_chain":
      return "Corporate chain";
    case "hospital_health_system":
      return "Health system";
    case "pe_backed_mso":
      return "PE / MSO";
    default:
      return null;
  }
}
