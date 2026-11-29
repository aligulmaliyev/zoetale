import { SeriesShell } from "@/components/series-shell";

export default async function SeriesLayout(props: LayoutProps<"/app/series/[seriesId]">) {
  const { seriesId } = await props.params;
  return <SeriesShell seriesId={seriesId}>{props.children}</SeriesShell>;
}
