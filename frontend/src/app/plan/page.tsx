import { redirect } from "next/navigation";

export default async function PlanRedirect({
  searchParams,
}: {
  searchParams: Promise<{ id?: string }>;
}) {
  const params = await searchParams;
  if (params?.id) {
    redirect(`/trip-planning?id=${encodeURIComponent(params.id)}`);
  }
  redirect("/trips/create");
}
