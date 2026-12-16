const JOB_TYPE_OPTIONS = {
  full_time: { label: "Full-time", values: ["full_time", "full-time", "full time", "fulltime"] },
  part_time: { label: "Part-time", values: ["part_time", "part-time", "part time", "parttime"] },
  contract: { label: "Contract", values: ["contract", "contractor"] },
  permanent: { label: "Permanent", values: ["permanent"] },
  temporary: { label: "Temporary", values: ["temporary", "temp"] },
  internship: { label: "Internship", values: ["internship", "intern"] },
  gig: { label: "Gig", values: ["gig", "freelance"] },
};

export type JobType = keyof typeof JOB_TYPE_OPTIONS;
export const JOB_TYPES = Object.keys(JOB_TYPE_OPTIONS) as JobType[];

export function jobTypeValues(type: JobType): string[] {
  return JOB_TYPE_OPTIONS[type].values;
}

export function jobTypeLabel(value: string | null): string | undefined {
  if (!value) return undefined;
  const canonical = JOB_TYPES.find((type) => jobTypeValues(type).includes(value));
  return canonical ? JOB_TYPE_OPTIONS[canonical].label : undefined;
}
