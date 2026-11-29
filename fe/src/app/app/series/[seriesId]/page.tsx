import { redirect } from "next/navigation";
import { routes } from "@/lib/routes";

export default async function SeriesPage(props: PageProps<"/app/series/[seriesId]">) {
  const { seriesId } = await props.params;
  redirect(routes.series(seriesId).episodes);
}
