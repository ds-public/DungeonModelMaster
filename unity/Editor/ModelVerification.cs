using System ;
using System.Collections.Generic ;
using System.IO ;

using Unity.Collections ;

using UnityEditor ;
using UnityEditor.Rendering ;
using UnityEditor.SceneManagement ;

using UnityEngine ;
using UnityEngine.Rendering ;
using UnityEngine.SceneManagement ;


namespace DungeonModelMaster
{
	/// <summary>
	/// 取り込んだモデルとアニメーションを、書き出した側の正解データと照合し、確認用のシーンを作る。
	/// ファイルの作成と変更は、設定したフォルダの中だけで行う。
	/// </summary>
	public static class ModelVerification
	{
		// 正解データの 1 頂点あたりの要素数
		private const int Stride = 15 ;

		// 位置（m）と向き（度）の許容差
		private const float PositionTolerance	= 0.002f ;
		private const float AngleTolerance		= 0.2f ;

		//-----------------------------------------------------------
		// 正解データと結果の形式

		// 値は JsonUtility が入れるため、代入がないという警告は当てはまらない
		#pragma warning disable 0649

		[Serializable]
		private sealed class Expected
		{
			public string	set ;
			public Part[]	parts ;
			public Clip[]	clips ;
			public Layout[]	layouts ;
		}

		[Serializable]
		private sealed class Part
		{
			public string	name ;
			public string[]	materials ;
			public int		triangles ;
			public float[]	corners ;
		}

		[Serializable]
		private sealed class Clip
		{
			public string	part ;
			public string	name ;
			public float	duration ;
			public bool		loop ;
			public int		events ;
			public Pose[]	poses ;
		}

		[Serializable]
		private sealed class Pose
		{
			public float	time ;
			public string	node ;
			public float[]	position ;
			public float[]	rotation ;
		}

		[Serializable]
		private sealed class Layout
		{
			public string	name ;
			public Item[]	items ;
			public Shot[]	cameras ;
		}

		[Serializable]
		private sealed class Item
		{
			public string	part ;
			public float[]	position ;
			public float[]	rotation ;
			public string[]	materials ;
		}

		[Serializable]
		private sealed class Shot
		{
			public string	name ;
			public float[]	eye ;
			public float[]	ahead ;
			public float[]	light ;
		}

		#pragma warning restore 0649

		[Serializable]
		private sealed class Report
		{
			public string			unityVersion ;
			public string			renderPipeline ;
			public string			colorSpace ;
			public string			shader ;
			public List<PartResult>	parts = new() ;
			public List<ClipResult>	clips = new() ;
			public List<string>		captures = new() ;
			public List<string>		shaderMessages = new() ;
			public string			error = "" ;
		}

		[Serializable]
		private sealed class PartResult
		{
			public string	name ;
			public bool		passed ;
			public int		triangles ;
			public int		expectedTriangles ;
			public int		vertices ;
			public int		unmatchedVertices ;
			public int		wrongTangents ;
			public int		wrongBitangents ;
			public float	maxColorError ;
			public Vector3	rootScale ;
			public string	materials ;
		}

		[Serializable]
		private sealed class ClipResult
		{
			public string	name ;
			public bool		passed ;
			public float	length ;
			public float	maxPositionError ;
			public float	maxAngleError ;
			public string	problem = "" ;
		}

		//-----------------------------------------------------------

		[MenuItem( "Tools/DungeonModelMaster/Verify Models", priority = 1 )]
		private static void Verify()
		{
			if( EditorApplication.isPlayingOrWillChangePlaymode )
			{
				EditorUtility.DisplayDialog( "DungeonModelMaster", "再生を止めてから実行してください。", "OK" ) ;
				return ;
			}

			// 作業中のシーンを失わないよう、未保存の変更があれば何もしない
			for( int i = 0 ; i < SceneManager.sceneCount ; i ++ )
			{
				if( SceneManager.GetSceneAt( i ).isDirty )
				{
					EditorUtility.DisplayDialog( "DungeonModelMaster", "未保存のシーンがあります。保存するか破棄してから実行してください。", "OK" ) ;
					return ;
				}
			}

			string root		= ImportSettings.Root ;
			string folder	= $"{root}/Verification" ;

			if( File.Exists( $"{folder}/expected.json" ) == false )
			{
				EditorUtility.DisplayDialog( "DungeonModelMaster", $"正解データがありません。\n{folder}/expected.json", "OK" ) ;
				return ;
			}

			var report = new Report()
			{
				unityVersion	= Application.unityVersion,
				renderPipeline	= GraphicsSettings.currentRenderPipeline == null ? "Built-in" : GraphicsSettings.currentRenderPipeline.GetType().Name,
				colorSpace		= PlayerSettings.colorSpace.ToString(),
				shader			= ImportSettings.UsesSurfaceShader ? ImportSettings.SurfaceShader : ImportSettings.StandardShader
			} ;

			SceneSetup[] setup = EditorSceneManager.GetSceneManagerSetup() ;

			try
			{
				PartList list	= PartImporter.Import( root ) ;
				var expected	= JsonUtility.FromJson<Expected>( File.ReadAllText( $"{folder}/expected.json" ) ) ;

				if( expected.set != list.set )
				{
					throw new InvalidDataException( $"正解データは別のセットのものです: {expected.set}" ) ;
				}

				foreach( Part part in expected.parts )
				{
					report.parts.Add( Compare( root, list, part ) ) ;
				}

				foreach( Clip clip in expected.clips )
				{
					report.clips.Add( Compare( root, list, clip ) ) ;
				}

				foreach( Layout layout in expected.layouts )
				{
					BuildScene( root, list, layout, report ) ;
				}
			}
			catch( Exception e )
			{
				report.error = e.ToString() ;
				Debug.LogException( e ) ;
			}
			finally
			{
				RestoreScenes( setup ) ;
				AddShaderMessages( report ) ;

				File.WriteAllText( $"{folder}/report.json", JsonUtility.ToJson( report, true ) ) ;
				AssetDatabase.Refresh() ;
			}

			int parts	= report.parts.FindAll( _ => _.passed ).Count ;
			int clips	= report.clips.FindAll( _ => _.passed ).Count ;

			EditorUtility.DisplayDialog
			(
				"DungeonModelMaster",
				report.error == "" ?
					$"照合が終わりました。\nモデルの一致 {parts} / {report.parts.Count}\nアニメーションの一致 {clips} / {report.clips.Count}\nシェーダーの警告とエラー {report.shaderMessages.Count}" :
					"照合の途中でエラーが発生しました。Console を確認してください。",
				"OK"
			) ;
		}

		private static void RestoreScenes( SceneSetup[] setup )
		{
			// 一度も保存していないシーンだけが開かれていた場合は、戻す対象がない
			if( setup.Length > 0 && Array.TrueForAll( setup, _ => string.IsNullOrEmpty( _.path ) == false ) )
			{
				EditorSceneManager.RestoreSceneManagerSetup( setup ) ;
			}
			else
			{
				EditorSceneManager.NewScene( NewSceneSetup.DefaultGameObjects, NewSceneMode.Single ) ;
			}
		}

		private static void AddShaderMessages( Report report )
		{
			Shader shader = Shader.Find( ImportSettings.SurfaceShader ) ;

			if( shader == null )
			{
				report.shaderMessages.Add( "専用シェーダーが見つかりません" ) ;
				return ;
			}

			foreach( ShaderMessage message in ShaderUtil.GetShaderMessages( shader ) )
			{
				report.shaderMessages.Add( $"{message.severity} {message.platform} {message.file}:{message.line} {message.message}" ) ;
			}
		}

		//-----------------------------------------------------------
		// モデルの照合

		/// <summary>読み込まれたメッシュの全頂点を、正解データの頂点と突き合わせる。</summary>
		private static PartResult Compare( string root, PartList list, Part part )
		{
			var prefab		= AssetDatabase.LoadAssetAtPath<GameObject>( PartImporter.GetPrefabPath( root, list, part.name ) ) ;
			var filter		= prefab.GetComponentInChildren<MeshFilter>() ;
			var renderer	= prefab.GetComponentInChildren<MeshRenderer>() ;
			Mesh mesh		= filter.sharedMesh ;

			string[] materials = Array.ConvertAll( renderer.sharedMaterials, _ => _ == null ? "なし" : _.name ) ;

			var result = new PartResult()
			{
				name				= part.name,
				expectedTriangles	= part.triangles,
				vertices			= mesh.vertexCount,
				rootScale			= filter.transform.lossyScale,
				materials			= string.Join( ", ", materials )
			} ;

			for( int i = 0 ; i < mesh.subMeshCount ; i ++ )
			{
				result.triangles += ( int )mesh.GetIndexCount( i ) / 3 ;
			}

			// 読み取り可能に設定していないメッシュも、エディタ上ではこの方法で読める
			using Mesh.MeshDataArray array = MeshUtility.AcquireReadOnlyMeshData( mesh ) ;
			Mesh.MeshData data = array[ 0 ] ;

			using var positions	= new NativeArray<Vector3>( data.vertexCount, Allocator.Temp ) ;
			using var normals	= new NativeArray<Vector3>( data.vertexCount, Allocator.Temp ) ;
			using var tangents	= new NativeArray<Vector4>( data.vertexCount, Allocator.Temp ) ;
			using var uvs		= new NativeArray<Vector2>( data.vertexCount, Allocator.Temp ) ;
			using var colors	= new NativeArray<Color>( data.vertexCount, Allocator.Temp ) ;

			data.GetVertices( positions ) ;
			data.GetNormals( normals ) ;
			data.GetTangents( tangents ) ;
			data.GetUVs( 0, uvs ) ;
			data.GetColors( colors ) ;

			for( int i = 0 ; i < data.vertexCount ; i ++ )
			{
				int corner = FindCorner( part.corners, positions[ i ], normals[ i ], uvs[ i ], colors[ i ].r ) ;

				if( corner < 0 )
				{
					result.unmatchedVertices ++ ;
					continue ;
				}

				Vector3 tangent		= tangents[ i ] ;
				Vector3 bitangent	= Vector3.Cross( normals[ i ], tangent ) * tangents[ i ].w ;

				result.maxColorError = Mathf.Max( result.maxColorError, Mathf.Abs( part.corners[ corner + 8 ] - colors[ i ].r ) ) ;

				if( Vector3.Dot( tangent, GetVector( part.corners, corner + 9 ) ) < 0.5f )
				{
					result.wrongTangents ++ ;
				}

				if( Vector3.Dot( bitangent, GetVector( part.corners, corner + 12 ) ) < 0.5f )
				{
					result.wrongBitangents ++ ;
				}
			}

			result.passed =
				result.triangles == result.expectedTriangles &&
				result.unmatchedVertices == 0 &&
				result.wrongTangents == 0 &&
				result.wrongBitangents == 0 &&
				result.maxColorError < 0.01f &&
				result.rootScale == Vector3.one &&
				result.materials == string.Join( ", ", part.materials ) ;

			return result ;
		}

		private static Vector3 GetVector( float[] values, int offset = 0 )
		{
			return new Vector3( values[ offset ], values[ offset + 1 ], values[ offset + 2 ] ) ;
		}

		private static Quaternion GetQuaternion( float[] values )
		{
			return new Quaternion( values[ 0 ], values[ 1 ], values[ 2 ], values[ 3 ] ) ;
		}

		/// <summary>位置、法線、UV が一致する頂点のうち、陰影が最も近いものを返す。なければ -1。</summary>
		private static int FindCorner( float[] corners, Vector3 position, Vector3 normal, Vector2 uv, float shade )
		{
			int best		= -1 ;
			float bestError	= float.MaxValue ;

			for( int i = 0 ; i < corners.Length ; i += Stride )
			{
				if( ( GetVector( corners, i ) - position ).sqrMagnitude > 1e-6f )
				{
					continue ;
				}

				if( Vector3.Dot( GetVector( corners, i + 3 ), normal ) < 0.999f )
				{
					continue ;
				}

				if( Mathf.Abs( corners[ i + 6 ] - uv.x ) > 1e-3f || Mathf.Abs( corners[ i + 7 ] - uv.y ) > 1e-3f )
				{
					continue ;
				}

				float error = Mathf.Abs( corners[ i + 8 ] - shade ) ;

				if( error < bestError )
				{
					best		= i ;
					bestError	= error ;
				}
			}

			return best ;
		}

		//-----------------------------------------------------------
		// アニメーションの照合

		/// <summary>Prefab に AnimationClip を当て、いくつかの時刻での姿勢を正解データと比べる。</summary>
		private static ClipResult Compare( string root, PartList list, Clip clip )
		{
			var result	= new ClipResult(){ name = clip.name } ;
			var asset	= LoadClip( root, list, clip.part, clip.name ) ;

			result.length = asset.length ;

			if( Mathf.Abs( asset.length - clip.duration ) > 0.001f || asset.isLooping != clip.loop || AnimationUtility.GetAnimationEvents( asset ).Length != clip.events )
			{
				result.problem = "長さ、繰り返し、合図のどれかが違う" ;
			}

			Scene scene = EditorSceneManager.NewPreviewScene() ;

			try
			{
				var prefab		= AssetDatabase.LoadAssetAtPath<GameObject>( PartImporter.GetPrefabPath( root, list, clip.part ) ) ;
				var instance	= ( GameObject )PrefabUtility.InstantiatePrefab( prefab, scene ) ;
				instance.AddComponent<Animator>() ;

				foreach( Pose pose in clip.poses )
				{
					asset.SampleAnimation( instance, pose.time ) ;
					Transform node = instance.transform.Find( pose.node ) ;

					if( node == null )
					{
						result.problem = $"部品がない: {pose.node}" ;
						break ;
					}

					result.maxPositionError	= Mathf.Max( result.maxPositionError, Vector3.Distance( node.localPosition, GetVector( pose.position ) ) ) ;
					result.maxAngleError	= Mathf.Max( result.maxAngleError, Quaternion.Angle( node.localRotation, GetQuaternion( pose.rotation ) ) ) ;
				}
			}
			finally
			{
				EditorSceneManager.ClosePreviewScene( scene ) ;
			}

			result.passed = result.problem == "" && result.maxPositionError < PositionTolerance && result.maxAngleError < AngleTolerance ;
			return result ;
		}

		private static AnimationClip LoadClip( string root, PartList list, string part, string name )
		{
			PartList.Action action	= Array.Find( list.Find( part ).animations, _ => _.name == name ) ?? throw new InvalidDataException( $"一覧にないアニメーションです: {name}" ) ;
			return AssetDatabase.LoadAssetAtPath<AnimationClip>( PartImporter.GetClipPath( root, action ) ) ;
		}

		//-----------------------------------------------------------
		// 迷宮の表示

		private static void BuildScene( string root, PartList list, Layout layout, Report report )
		{
			Scene scene = EditorSceneManager.NewScene( NewSceneSetup.EmptyScene, NewSceneMode.Single ) ;

			RenderSettings.skybox			= null ;
			RenderSettings.ambientMode		= AmbientMode.Flat ;
			// 光と環境光は、dmm render の既定の見た目に最も近づく値。光の減り方が違うため、完全には一致しない
			RenderSettings.ambientLight		= new Color( 0.67f, 0.66f, 0.60f ) ;
			RenderSettings.fog				= true ;
			RenderSettings.fogMode			= FogMode.Linear ;
			RenderSettings.fogColor			= Color.black ;
			RenderSettings.fogStartDistance	= 5 ;
			RenderSettings.fogEndDistance	= 27 ;

			var parent	= new GameObject( layout.name ) ;
			var doors	= new List<( GameObject, AnimationClip )>() ;

			foreach( Item item in layout.items )
			{
				PartList.Part part	= list.Find( item.part ) ;
				var prefab			= AssetDatabase.LoadAssetAtPath<GameObject>( PartImporter.GetPrefabPath( root, list, item.part ) ) ;
				var instance		= ( GameObject )PrefabUtility.InstantiatePrefab( prefab, parent.transform ) ;

				instance.transform.SetPositionAndRotation( GetVector( item.position ), GetQuaternion( item.rotation ) ) ;

				if( item.materials.Length > 0 )
				{
					instance.GetComponentInChildren<MeshRenderer>().sharedMaterials = Array.ConvertAll( item.materials, _ => LoadMaterial( root, list, _ ) ) ;
				}

				if( part.animations != null && part.animations.Length > 0 )
				{
					AnimationClip[] clips = Array.ConvertAll( part.animations, _ => LoadClip( root, list, part.id, _.name ) ) ;

					// DoorLoop が必要とする Animator も、ここで付く
					instance.AddComponent<DoorLoop>().SetClips( clips ) ;
					doors.Add( ( instance, clips[ 0 ] ) ) ;
				}
			}

			var light = new GameObject( "Player Light" ).AddComponent<Light>() ;
			light.type		= LightType.Point ;
			light.color		= new Color( 1.0f, 0.936f, 0.858f ) ;
			light.intensity	= 22 ;
			light.range		= 30 ;
			light.shadows	= LightShadows.None ;

			var camera = new GameObject( "Player Camera" ).AddComponent<Camera>() ;
			camera.fieldOfView		= 60 ;
			camera.nearClipPlane	= 0.05f ;
			camera.farClipPlane		= 100 ;
			camera.clearFlags		= CameraClearFlags.SolidColor ;
			camera.backgroundColor	= Color.black ;

			// 最初の視点でシーンを保存するため、後ろから順に撮影する
			for( int i = layout.cameras.Length - 1 ; i >= 0 ; i -- )
			{
				Shot shot = layout.cameras[ i ] ;

				camera.transform.SetPositionAndRotation( GetVector( shot.eye ), Quaternion.LookRotation( GetVector( shot.ahead ) ) ) ;
				light.transform.position = GetVector( shot.light ) ;

				Capture( camera, $"{root}/Verification/Captures/{shot.name}.png", report ) ;
			}

			string path = $"{root}/Scenes/{layout.name}.unity" ;
			PartImporter.EnsureFolder( path ) ;
			EditorSceneManager.SaveScene( scene, path ) ;

			// 途中まで開いた姿勢は、保存したシーンに残さない
			if( doors.Count > 0 )
			{
				foreach( ( GameObject door, AnimationClip clip ) in doors )
				{
					clip.SampleAnimation( door, clip.length * 0.6f ) ;
				}

				Capture( camera, $"{root}/Verification/Captures/{layout.cameras[ 0 ].name}_opening.png", report ) ;
			}
		}

		private static Material LoadMaterial( string root, PartList list, string name )
		{
			foreach( PartList.Image image in PartImporter.GetImages( list ) )
			{
				if( image.id == name )
				{
					return AssetDatabase.LoadAssetAtPath<Material>( PartImporter.GetMaterialPath( root, image ) ) ;
				}
			}

			throw new InvalidDataException( $"一覧にない材質です: {name}" ) ;
		}

		private static void Capture( Camera camera, string path, Report report )
		{
			const int Width		= 1920 ;
			const int Height	= 1080 ;

			var target				= new RenderTexture( Width, Height, 24, RenderTextureFormat.ARGB32, RenderTextureReadWrite.sRGB ){ antiAliasing = 4 } ;
			var image				= new Texture2D( Width, Height, TextureFormat.RGB24, false ) ;
			RenderTexture active	= RenderTexture.active ;

			try
			{
				camera.targetTexture = target ;
				camera.Render() ;

				RenderTexture.active = target ;
				image.ReadPixels( new Rect( 0, 0, Width, Height ), 0, 0 ) ;
				image.Apply() ;

				PartImporter.EnsureFolder( path ) ;
				File.WriteAllBytes( path, image.EncodeToPNG() ) ;
				report.captures.Add( path ) ;
			}
			finally
			{
				camera.targetTexture	= null ;
				RenderTexture.active	= active ;
				UnityEngine.Object.DestroyImmediate( target ) ;
				UnityEngine.Object.DestroyImmediate( image ) ;
			}
		}
	}
}
