// Unity のない環境で C# をコンパイルし、計算を確かめるための最小限の型。
// 計算に使うもの（Vector3、Quaternion、AnimationCurve、JsonUtility）だけを実装し、ほかは宣言だけとする。
// Unity の実際の動作は、利用者が Verify Models で確かめる。

using System ;
using System.Collections.Generic ;
using System.Linq ;
using System.Text.Json ;

namespace UnityEngine
{
	public struct Vector2 { public float x, y ; public Vector2( float x, float y ) { this.x = x ; this.y = y ; } }

	public struct Vector3
	{
		public float x, y, z ;
		public Vector3( float x, float y, float z ) { this.x = x ; this.y = y ; this.z = z ; }
		public static Vector3 one => new( 1, 1, 1 ) ;
		public float sqrMagnitude => Dot( this, this ) ;
		public static float Dot( Vector3 a, Vector3 b ) => a.x * b.x + a.y * b.y + a.z * b.z ;
		public static Vector3 Cross( Vector3 a, Vector3 b ) => new( a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x ) ;
		public static float Distance( Vector3 a, Vector3 b ) => MathF.Sqrt( ( a - b ).sqrMagnitude ) ;
		public static Vector3 operator +( Vector3 a, Vector3 b ) => new( a.x + b.x, a.y + b.y, a.z + b.z ) ;
		public static Vector3 operator -( Vector3 a, Vector3 b ) => new( a.x - b.x, a.y - b.y, a.z - b.z ) ;
		public static Vector3 operator *( Vector3 a, float k ) => new( a.x * k, a.y * k, a.z * k ) ;
		public static bool operator ==( Vector3 a, Vector3 b ) => ( a - b ).sqrMagnitude < 1e-10f ;
		public static bool operator !=( Vector3 a, Vector3 b ) => ( a == b ) == false ;
		public override bool Equals( object o ) => o is Vector3 v && this == v ;
		public override int GetHashCode() => 0 ;
	}

	public struct Vector4 { public float x, y, z, w ; public static implicit operator Vector3( Vector4 v ) => new( v.x, v.y, v.z ) ; }

	public struct Quaternion
	{
		public float x, y, z, w ;
		public Quaternion( float x, float y, float z, float w ) { this.x = x ; this.y = y ; this.z = z ; this.w = w ; }
		public static float Dot( Quaternion a, Quaternion b ) => a.x * b.x + a.y * b.y + a.z * b.z + a.w * b.w ;
		public static float Angle( Quaternion a, Quaternion b ) => 0 ;
		public static Quaternion LookRotation( Vector3 v ) => default ;

		public static Quaternion operator *( Quaternion a, Quaternion b ) => new(
			a.w * b.x + a.x * b.w + a.y * b.z - a.z * b.y, a.w * b.y + a.y * b.w + a.z * b.x - a.x * b.z,
			a.w * b.z + a.z * b.w + a.x * b.y - a.y * b.x, a.w * b.w - a.x * b.x - a.y * b.y - a.z * b.z ) ;

		// Unity は Z、X、Y の順に回す
		public static Quaternion Euler( float x, float y, float z )
		{
			static ( float, float ) Half( float d ) => MathF.SinCos( d * MathF.PI / 360 ) ;
			var ( sx, cx ) = Half( x ) ; var ( sy, cy ) = Half( y ) ; var ( sz, cz ) = Half( z ) ;
			return new Quaternion( 0, sy, 0, cy ) * new Quaternion( sx, 0, 0, cx ) * new Quaternion( 0, 0, sz, cz ) ;
		}
	}

	public struct Color { public float r, g, b, a ; public Color( float r, float g, float b ) { this.r = r ; this.g = g ; this.b = b ; a = 1 ; } public static Color black => default ; }
	public struct Rect { public Rect( float x, float y, float w, float h ) {} }

	public static class Mathf
	{
		public static float Max( float a, float b ) => MathF.Max( a, b ) ;
		public static float Abs( float a ) => MathF.Abs( a ) ;
		public static int CeilToInt( float a ) => ( int )MathF.Ceiling( a ) ;
	}

	public struct Keyframe { public float time, value, inTangent, outTangent ; public Keyframe( float t, float v, float i, float o ) { time = t ; value = v ; inTangent = i ; outTangent = o ; } }

	public class AnimationCurve
	{
		public Keyframe[] keys ;
		public AnimationCurve( params Keyframe[] keys ) { this.keys = keys ; }

		/// <summary>3 次エルミート補間。接線が無限大の区間は、前の値を保つ。</summary>
		public float Evaluate( float time )
		{
			if( time <= keys[ 0 ].time ) return keys[ 0 ].value ;
			if( time >= keys[ ^ 1 ].time ) return keys[ ^ 1 ].value ;
			int i = Array.FindLastIndex( keys, _ => _.time <= time ) ;
			Keyframe a = keys[ i ], b = keys[ i + 1 ] ;
			if( float.IsInfinity( a.outTangent ) || float.IsInfinity( b.inTangent ) ) return a.value ;
			float d = b.time - a.time, t = ( time - a.time ) / d, t2 = t * t, t3 = t2 * t ;
			return ( 2 * t3 - 3 * t2 + 1 ) * a.value + ( t3 - 2 * t2 + t ) * d * a.outTangent + ( 3 * t2 - 2 * t3 ) * b.value + ( t3 - t2 ) * d * b.inTangent ;
		}
	}

	public static class JsonUtility
	{
		public static T FromJson<T>( string text ) => JsonSerializer.Deserialize<T>( text, new JsonSerializerOptions(){ IncludeFields = true } ) ;
		public static string ToJson( object value, bool pretty ) => "" ;
	}

	public class Object { public string name ; public static void DestroyImmediate( Object o ) {} }
	public class Component : Object { public Transform transform ; public GameObject gameObject ; public T GetComponent<T>() => default ; }
	public class Behaviour : Component {}
	public class MonoBehaviour : Behaviour {}
	public class Transform : Component
	{
		public int childCount ;
		public Vector3 localPosition, position, lossyScale ;
		public Quaternion localRotation ;
		public Transform GetChild( int i ) => null ;
		public Transform Find( string n ) => null ;
		public void SetPositionAndRotation( Vector3 p, Quaternion r ) {}
		public void SetLocalPositionAndRotation( Vector3 p, Quaternion r ) {}
	}
	public class GameObject : Object
	{
		public Transform transform ;
		public GameObject( string n ) {}
		public T AddComponent<T>() where T : Component => null ;
		public T GetComponentInChildren<T>() => default ;
	}
	public class Animator : Behaviour {}
	public class AnimationEvent { public float time ; public string functionName ; public SendMessageOptions messageOptions ; }
	public enum SendMessageOptions { RequireReceiver, DontRequireReceiver }
	public class AnimationClip : Object
	{
		public float frameRate ;
		public float length => Curves.Max( _ => _.Item2.keys[ ^ 1 ].time ) ;
		public bool isLooping ;
		public void SampleAnimation( GameObject g, float t ) {}
		public List<( UnityEditor.EditorCurveBinding, AnimationCurve )> Curves = new() ;
		public AnimationEvent[] Events ;
	}
	public class Shader : Object { public static Shader Find( string n ) => null ; }
	public class Texture : Object {}
	public enum TextureFormat { RGB24 }
	public enum TextureWrapMode { Repeat }
	public enum RenderTextureFormat { ARGB32 }
	public enum RenderTextureReadWrite { sRGB }
	public class Texture2D : Texture { public Texture2D( int w, int h, TextureFormat f, bool m ) {} public void ReadPixels( Rect r, int x, int y ) {} public void Apply() {} public byte[] EncodeToPNG() => null ; }
	public class RenderTexture : Texture { public RenderTexture( int w, int h, int d, RenderTextureFormat f, RenderTextureReadWrite r ) {} public int antiAliasing ; public static RenderTexture active ; }
	public class Material : Object
	{
		public Material( Shader s ) {}
		public Shader shader ;
		public void SetFloat( string n, float v ) {}
		public void SetTexture( string n, Texture t ) {}
		public Texture GetTexture( string n ) => null ;
		public void EnableKeyword( string n ) {}
	}
	public class Mesh : Object
	{
		public int vertexCount, subMeshCount ;
		public uint GetIndexCount( int i ) => 0 ;
		public struct MeshDataArray : IDisposable { public MeshData this[ int i ] => default ; public void Dispose() {} }
		public struct MeshData
		{
			public int vertexCount => 0 ;
			public void GetVertices( Unity.Collections.NativeArray<Vector3> a ) {}
			public void GetNormals( Unity.Collections.NativeArray<Vector3> a ) {}
			public void GetTangents( Unity.Collections.NativeArray<Vector4> a ) {}
			public void GetUVs( int c, Unity.Collections.NativeArray<Vector2> a ) {}
			public void GetColors( Unity.Collections.NativeArray<Color> a ) {}
		}
	}
	public class MeshFilter : Component { public Mesh sharedMesh ; }
	public class MeshRenderer : Component { public Material[] sharedMaterials ; }
	public enum LightType { Point }
	public enum LightShadows { None }
	public class Light : Behaviour { public LightType type ; public Color color ; public float intensity, range ; public LightShadows shadows ; }
	public enum CameraClearFlags { SolidColor }
	public class Camera : Behaviour { public float fieldOfView, nearClipPlane, farClipPlane ; public CameraClearFlags clearFlags ; public Color backgroundColor ; public RenderTexture targetTexture ; public void Render() {} }
	public enum FogMode { Linear }
	public static class RenderSettings { public static Material skybox ; public static Rendering.AmbientMode ambientMode ; public static Color ambientLight, fogColor ; public static bool fog ; public static FogMode fogMode ; public static float fogStartDistance, fogEndDistance ; }
	public static class Application { public static string dataPath, unityVersion ; }
	public static class Time { public static float deltaTime ; }
	public static class Debug { public static void LogException( Exception e ) {} }
	public enum ColorSpace { Linear }
	public class GUILayoutOption {}
	public static class GUILayout { public static bool Button( string t, params GUILayoutOption[] o ) => false ; }
	[AttributeUsage( AttributeTargets.Field )] public class SerializeField : Attribute {}
	[AttributeUsage( AttributeTargets.Class )] public class RequireComponent : Attribute { public RequireComponent( Type t ) {} }
}

namespace UnityEngine.Playables { public struct PlayableGraph { public bool IsValid() => false ; public void Destroy() {} } public static class AnimationPlayableUtilities { public static void PlayClip( Animator a, AnimationClip c, out PlayableGraph g ) { g = default ; } } }
namespace UnityEngine.Rendering { public enum AmbientMode { Flat } public class RenderPipelineAsset : Object {} public static class GraphicsSettings { public static RenderPipelineAsset currentRenderPipeline ; } }
namespace UnityEngine.SceneManagement { public struct Scene { public bool isDirty ; } public static class SceneManager { public static int sceneCount ; public static Scene GetSceneAt( int i ) => default ; public static void MoveGameObjectToScene( GameObject g, Scene s ) {} } }
namespace Unity.Collections { public enum Allocator { Temp } public struct NativeArray<T> : IDisposable { public NativeArray( int n, Allocator a ) {} public T this[ int i ] => default ; public void Dispose() {} } }

namespace UnityEditor
{
	using UnityEngine ;

	[AttributeUsage( AttributeTargets.Method )] public class MenuItem : Attribute { public MenuItem( string n ) {} public int priority ; }
	public static class EditorApplication { public static bool isPlayingOrWillChangePlaymode ; }
	public static class EditorPrefs { public static string GetString( string k, string d ) => d ; public static void SetString( string k, string v ) {} public static bool GetBool( string k, bool d ) => d ; public static void SetBool( string k, bool v ) {} }
	public static class EditorUtility { public static bool DisplayDialog( string t, string m, string o ) => true ; public static void DisplayProgressBar( string t, string m, float p ) {} public static void ClearProgressBar() {} public static void SetDirty( Object o ) {} public static void CopySerialized( Object a, Object b ) {} }
	public static class AssetDatabase
	{
		public static void Refresh() {}
		public static bool IsValidFolder( string p ) => false ;
		public static string CreateFolder( string p, string n ) => "" ;
		public static T LoadAssetAtPath<T>( string p ) where T : Object => null ;
		public static void CreateAsset( Object o, string p ) {}
		public static void SaveAssetIfDirty( Object o ) {}
	}
	public class AssetImporter : Object
	{
		public string userData ;
		public static AssetImporter GetAtPath( string p ) => null ;
		public void SaveAndReimport() {}
		public struct SourceAssetIdentifier { public SourceAssetIdentifier( Type t, string n ) {} }
		public Dictionary<SourceAssetIdentifier, Object> GetExternalObjectMap() => null ;
		public void AddRemap( SourceAssetIdentifier i, Object o ) {}
	}
	public enum TextureImporterType { Default, NormalMap }
	public class TextureImporter : AssetImporter { public TextureImporterType textureType ; public bool sRGBTexture, mipmapEnabled ; public TextureWrapMode wrapMode ; public int anisoLevel ; }
	public enum ModelImporterNormals { Import }
	public enum ModelImporterTangents { CalculateMikk }
	public enum ModelImporterAnimationType { None }
	public class ModelImporter : AssetImporter { public ModelImporterNormals importNormals ; public ModelImporterTangents importTangents ; public bool importCameras, importLights, importAnimation ; public ModelImporterAnimationType animationType ; }
	public static class PrefabUtility
	{
		public static Object InstantiatePrefab( Object o, SceneManagement.SceneRef s ) => null ;
		public static Object InstantiatePrefab( Object o, UnityEngine.SceneManagement.Scene s ) => null ;
		public static Object InstantiatePrefab( Object o, Transform t ) => null ;
		public static GameObject SaveAsPrefabAsset( GameObject g, string p ) => null ;
		public static GameObject LoadPrefabContents( string p ) => null ;
		public static void UnloadPrefabContents( GameObject g ) {}
		public static T GetCorrespondingObjectFromSource<T>( T o ) where T : Object => null ;
		public static string GetPrefabAssetPathOfNearestInstanceRoot( Object o ) => null ;
	}
	public struct EditorCurveBinding { public string path, propertyName ; public static EditorCurveBinding FloatCurve( string p, Type t, string n ) => new(){ path = p, propertyName = n } ; }
	public class AnimationClipSettings { public bool loopTime ; }
	public static class AnimationUtility
	{
		private static readonly AnimationClipSettings s_settings = new() ;
		public static void SetEditorCurves( AnimationClip c, EditorCurveBinding[] b, AnimationCurve[] v ) { c.Curves = b.Zip( v ).Select( _ => ( _.First, _.Second ) ).ToList() ; }
		public static AnimationClipSettings GetAnimationClipSettings( AnimationClip c ) => s_settings ;
		public static void SetAnimationClipSettings( AnimationClip c, AnimationClipSettings s ) { c.isLooping = s.loopTime ; }
		public static void SetAnimationEvents( AnimationClip c, AnimationEvent[] e ) { c.Events = e ; }
		public static AnimationEvent[] GetAnimationEvents( AnimationClip c ) => c.Events ;
	}
	public static class MeshUtility { public static Mesh.MeshDataArray AcquireReadOnlyMeshData( Mesh m ) => default ; }
	public static class PlayerSettings { public static ColorSpace colorSpace ; }
	public static class ShaderUtil { public static Rendering.ShaderMessage[] GetShaderMessages( Shader s ) => null ; }
	public class EditorWindow : Object { public Vector2 minSize ; public static T GetWindow<T>( bool u, string t ) where T : EditorWindow => null ; }
	public enum MessageType { Info, Warning }
	public static class EditorGUILayout { public static void Space() {} public static string TextField( string l, string v, params GUILayoutOption[] o ) => v ; public static void HelpBox( string m, MessageType t ) {} public static int Popup( string l, int i, string[] v, params GUILayoutOption[] o ) => i ; }
	public static class EditorGUI { public sealed class DisabledScope : IDisposable { public DisabledScope( bool d ) {} public void Dispose() {} } }
}

namespace UnityEditor.Rendering { public struct ShaderMessage { public string message, file ; public int line ; public object severity, platform ; } }
namespace UnityEditor.SceneManagement
{
	using UnityEngine.SceneManagement ;

	public struct SceneRef {}
	public class SceneSetup { public string path ; }
	public enum NewSceneSetup { EmptyScene, DefaultGameObjects }
	public enum NewSceneMode { Single }
	public static class EditorSceneManager
	{
		public static SceneSetup[] GetSceneManagerSetup() => null ;
		public static void RestoreSceneManagerSetup( SceneSetup[] s ) {}
		public static Scene NewScene( NewSceneSetup s, NewSceneMode m ) => default ;
		public static Scene NewPreviewScene() => default ;
		public static bool ClosePreviewScene( Scene s ) => true ;
		public static bool SaveScene( Scene s, string p ) => true ;
	}
}

/// <summary>AnimationClip への変換を実行し、指定した時刻での値を JSON で返す。</summary>
public static class Program
{
	public static int Main( string[] args )
	{
		var list	= DungeonModelMaster.PartList.Load( args[ 0 ] ) ;
		var result	= new List<object>() ;

		foreach( var part in list.parts )
		{
			foreach( var action in part.animations ?? Array.Empty<DungeonModelMaster.PartList.Action>() )
			{
				UnityEngine.AnimationClip clip = DungeonModelMaster.ClipBuilder.Build( $"{args[ 0 ]}/{action.file}", part ) ;
				var samples = new List<object>() ;

				foreach( float time in args.Skip( 1 ).Select( _ => float.Parse( _, System.Globalization.CultureInfo.InvariantCulture ) * clip.length ) )
				{
					samples.Add( new { time, values = clip.Curves.ToDictionary( _ => $"{_.Item1.path}/{_.Item1.propertyName}", _ => _.Item2.Evaluate( time ) ) } ) ;
				}

				result.Add( new { part = part.id, action.name, file = action.FileName, clip.length, loop = clip.isLooping, events = clip.Events.Length, samples } ) ;
			}
		}

		Console.OutputEncoding = new System.Text.UTF8Encoding( false ) ;
		Console.WriteLine( JsonSerializer.Serialize( result ) ) ;
		return 0 ;
	}
}
