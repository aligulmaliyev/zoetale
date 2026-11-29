import { AnimationStage } from "@/components/animation-stage";

export default async function AnimationPage(
  props: PageProps<"/app/projects/[projectId]/animation">,
) {
  const { projectId } = await props.params;
  return <AnimationStage projectId={projectId} />;
}
