import { RenderStage } from "@/components/render-stage";

export default async function RenderPage(props: PageProps<"/app/projects/[projectId]/render">) {
  const { projectId } = await props.params;
  return <RenderStage projectId={projectId} />;
}
