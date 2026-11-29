import { StoryboardStage } from "@/components/storyboard-stage";

export default async function StoryboardPage(
  props: PageProps<"/app/projects/[projectId]/storyboard">,
) {
  const { projectId } = await props.params;
  return <StoryboardStage projectId={projectId} />;
}
